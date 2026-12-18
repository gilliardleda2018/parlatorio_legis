# SPDX-License-Identifier: AGPL-3.0-only
"""Usuários do LEGIS geridos pelo Controle Aggilli (protocolo aggilli-ecossistema-v1).

O Controle (controle.aggillintelligence.com.br › Usuários e acesso › Ecossistema) lista, cria, bloqueia, libera,
redefine o PIN e exclui os acessos desta Câmara, e suspende a Câmara inteira por inadimplência. Cada pedido chega
assinado com a chave Ed25519 do ecossistema, que fica só no Controle; aqui fica a pública (`CONTROLE_ECOSSISTEMA_CHAVE`).
Sem ela todas as rotas respondem 404: a função nasce desligada.

    aggilli-ecossistema-v1\\n<id do sistema>\\n<MÉTODO>\\n<caminho a partir de /ecossistema, com ?query>\\n<data unix>\\n<nonce>\\n<ator>\\n<sha256 do corpo>

O id do sistema é `legis` (ou o de `LEGIS_ECOSSISTEMA_ID`, um por Câmara quando o Controle gerir várias: assim um
pedido assinado para uma Câmara não vale em outra). Vale por 2 minutos e cada nonce uma vez.

No LEGIS não há senha nem e-mail: cada um entra com um PIN. Há uma organização só (id 1, a Câmara desta instalação) e
dois tipos de acesso: o painel da Presidência (conta única, `presidente`, perfil `admin`) e cada parlamentar (id do
LEGIS, perfil `parlamentar` ou `lider`). A "senha temporária" é um PIN novo de 8 dígitos, devolvido uma vez e trocado
no primeiro acesso. A suspensão impede o login e o uso das sessões abertas; nada é apagado.

Suspensão com o plenário em curso (presença registrada, orador na tribuna ou votação aberta): fica agendada e só
vale quando a Presidência encerra a sessão, para não interromper uma votação nem anular a sessão. Se a sessão não
for encerrada em LIMITE_AGENDADA segundos (padrão 12 h), a suspensão passa a valer mesmo assim.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import unicodedata
from datetime import datetime, timezone

import ed25519

VERSAO = "aggilli-ecossistema-v1"
JANELA = 120
MAX_CORPO = 16 * 1024
NONCE_VALIDADE = 600
ORG = "1"
LIMITE_AGENDADA = int(os.environ.get("ECOSSISTEMA_LIMITE_SUSPENSAO_AGENDADA", 12 * 3600))
PRESIDENTE = "presidente"
AVISO_SUSPENSA = "Acesso suspenso por pendência financeira; fale com a Aggilli."
AVISO_BLOQUEADO = "Seu acesso ao LEGIS está bloqueado. Fale com a Presidência da Câmara."
PERFIS = {"admin": "Presidência (painel do plenário)", "lider": "Parlamentar — líder de bancada", "parlamentar": "Parlamentar"}
_NONCE = re.compile(r"[A-Za-z0-9_-]{16,64}")
_ATOR = re.compile(r"[A-Za-z0-9_.@-]{1,80}")
_ID = r"[A-Za-z0-9_-]{1,64}"
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_ROTAS = [  # (método, padrão do caminho sem a query, operação, lê corpo JSON)
    ("GET", r"/ecossistema/perfis", "perfis", False),
    ("GET", r"/ecossistema/organizacoes", "organizacoes", False),
    ("POST", rf"/ecossistema/organizacoes/(?P<org>{_ID})/suspender", "suspender", True),
    ("POST", rf"/ecossistema/organizacoes/(?P<org>{_ID})/reativar", "reativar", True),
    ("GET", rf"/ecossistema/organizacoes/(?P<org>{_ID})/usuarios", "usuarios", False),
    ("POST", rf"/ecossistema/organizacoes/(?P<org>{_ID})/usuarios", "criar", True),
    ("PATCH", rf"/ecossistema/organizacoes/(?P<org>{_ID})/usuarios/(?P<uid>{_ID})", "alterar", True),
    ("DELETE", rf"/ecossistema/organizacoes/(?P<org>{_ID})/usuarios/(?P<uid>{_ID})", "excluir", False),
    ("POST", rf"/ecossistema/organizacoes/(?P<org>{_ID})/usuarios/(?P<uid>{_ID})/bloquear", "bloquear", False),
    ("POST", rf"/ecossistema/organizacoes/(?P<org>{_ID})/usuarios/(?P<uid>{_ID})/liberar", "liberar", False),
    ("POST", rf"/ecossistema/organizacoes/(?P<org>{_ID})/usuarios/(?P<uid>{_ID})/senha", "senha", False),
]


class Recusa(Exception):
    def __init__(self, status: int, detalhe: str):
        super().__init__(detalhe)
        self.status, self.detalhe = status, detalhe


def estado_padrao() -> dict:
    """Guardado em S["_ecossistema"] (privado: nunca vai para as telas)."""
    return {"suspensao": None, "bloqueados": [], "emails": {}, "presidenteTemporario": False}


def sistema() -> str:
    s = (os.environ.get("LEGIS_ECOSSISTEMA_ID") or "legis").strip()
    return s if re.fullmatch(r"[a-z0-9_-]{1,40}", s) else "legis"


def chave() -> str:
    return (os.environ.get("CONTROLE_ECOSSISTEMA_CHAVE") or "").strip()


def mensagem(sist, metodo, caminho, data, nonce, ator, corpo: bytes) -> bytes:
    return "\n".join([VERSAO, sist, metodo.upper(), caminho, data, nonce, ator, hashlib.sha256(corpo).hexdigest()]).encode()


def _unb64(v: str) -> bytes:
    return base64.urlsafe_b64decode(v + "=" * (-len(v) % 4))


def novo_pin() -> str:
    """PIN temporário: 8 dígitos aleatórios, nunca uma sequência óbvia (vale também em TROCA_PIN=0)."""
    while True:
        pin = f"{secrets.randbelow(10 ** 8):08d}"
        if len(set(pin)) > 2 and pin not in "0123456789012345678909876543210987654321":
            return pin


def _slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:60] or "camara"


def _chave_nome(texto: str) -> str:
    return " ".join(_slug(texto).split("-"))


class Ecossistema:
    """Liga o protocolo ao estado do LEGIS. `remover_parl(pid)` reaproveita a exclusão do painel (levanta `erro_regra`
    com a mensagem quando não pode, ex.: o parlamentar está com a palavra)."""

    def __init__(self, db, estado, trava, registrar, confirmar, hash_pin, novo_id, remover_parl, erro_regra,
                 sessao_em_curso=lambda: False):
        self.sessao_em_curso = sessao_em_curso  # plenário com atividade: a suspensão espera o encerramento
        self.db, self.S, self.trava = db, estado, trava
        self.registrar, self.confirmar, self.hash_pin = registrar, confirmar, hash_pin
        self.novo_id, self.remover_parl, self.erro_regra = novo_id, remover_parl, erro_regra
        db.execute("create table if not exists ecossistema_nonces (nonce text primary key, ts integer not null)")
        db.commit()

    # ------------------------------------------------------------------ estado
    @property
    def e(self) -> dict:
        return self.S.setdefault("_ecossistema", estado_padrao())

    def suspensa(self) -> bool:
        """Suspensão valendo agora. Agendada (plenário em curso) só vale depois do encerramento ou do limite."""
        x = self.e.get("suspensao")
        if not x:
            return False
        if x.get("agendada"):
            return time.time() >= x.get("limite", 0)
        return True

    def suspensao_agendada(self) -> bool:
        x = self.e.get("suspensao")
        return bool(x and x.get("agendada") and not self.suspensa())

    def efetivar_agendada(self, motivo_evento: str = "sessao_encerrada"):
        """Chamado (sob a trava) quando a Presidência encerra a sessão: a suspensão agendada passa a valer."""
        x = self.e.get("suspensao")
        if not x or not x.get("agendada"):
            return False
        x.pop("agendada", None)
        x.pop("limite", None)
        x["efetivadaEm"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._auditar(x.get("ator") or "sistema", "suspensao_efetivada", evento=motivo_evento)
        return True

    def bloqueado(self, pid) -> bool:
        return bool(pid) and pid in self.e["bloqueados"]

    def _revogar(self, papel: str, pid=None):
        self.S["_tokens"] = {t: a for t, a in self.S["_tokens"].items()
                             if not (a.get("papel") == papel and a.get("pid") == pid)}

    # ------------------------------------------------------------------ HTTP
    def rota(self, metodo: str, caminho_bruto: str, cabecalhos, corpo: bytes) -> tuple[int, dict] | None:
        """(código, JSON) para /v1/ecossistema/...; None se o caminho não for daqui."""
        if not caminho_bruto.startswith("/v1/ecossistema"):
            return None
        if not chave():
            return 404, {"detail": "Not Found"}
        caminho = caminho_bruto[len("/v1"):]
        so_caminho = caminho.split("?", 1)[0]
        achou, existe = None, False
        for m, padrao, nome, com_corpo in _ROTAS:
            r = re.fullmatch(padrao, so_caminho)
            if r:
                existe = True
                if m == metodo:
                    achou = (nome, com_corpo, r.groupdict())
        if not achou:
            return (405, {"detail": "Método não permitido"}) if existe else (404, {"detail": "Não encontrado"})
        if len(corpo) > MAX_CORPO:
            return 413, {"detail": "Corpo grande demais"}
        nome, com_corpo, params = achou
        try:
            ator = self._conferir(metodo, caminho, cabecalhos, corpo)
            dados = None
            if com_corpo:
                try:
                    dados = json.loads(corpo or b"{}")
                except ValueError:
                    raise Recusa(422, "Corpo deve ser um objeto JSON") from None
                if not isinstance(dados, dict):
                    raise Recusa(422, "Corpo deve ser um objeto JSON")
            with self.trava:
                if "org" in params and params["org"] != ORG:
                    raise Recusa(404, "Câmara não encontrada")
                resposta = getattr(self, "_" + nome)(ator, params.get("uid"), dados)
        except Recusa as r:
            return r.status, {"detail": r.detalhe}
        return (201 if nome == "criar" else 200), resposta

    def _conferir(self, metodo, caminho, h, corpo: bytes) -> str:
        data, nonce, ator = h.get("X-Aggilli-Data") or "", h.get("X-Aggilli-Nonce") or "", h.get("X-Aggilli-Ator") or ""
        if not _NONCE.fullmatch(nonce) or not _ATOR.fullmatch(ator) or not data.isdigit() or len(data) > 12:
            raise Recusa(401, "Cabeçalhos do Controle ausentes ou inválidos")
        if abs(time.time() - int(data)) > JANELA:
            raise Recusa(401, "Pedido fora da janela de 2 minutos")
        try:
            publica, assinatura = _unb64(chave()), _unb64(h.get("X-Aggilli-Assinatura") or "")
        except ValueError:
            raise Recusa(401, "Assinatura do Controle inválida") from None
        if not ed25519.verificar(publica, mensagem(sistema(), metodo, caminho, data, nonce, ator, corpo), assinatura):
            raise Recusa(401, "Assinatura do Controle inválida")
        with self.trava:
            agora = int(time.time())
            self.db.execute("delete from ecossistema_nonces where ts < ?", (agora - NONCE_VALIDADE,))
            try:
                self.db.execute("insert into ecossistema_nonces (nonce, ts) values (?, ?)", (nonce, agora))
            except Exception:  # sqlite3.IntegrityError: nonce já usado
                self.db.rollback()
                raise Recusa(401, "Pedido repetido") from None
            self.db.commit()
        return ator

    # ------------------------------------------------------------------ apoio
    def _parl(self, uid) -> dict:
        for p in self.S["parls"]:
            if p["id"] == uid:
                return p
        raise Recusa(404, "Usuário não encontrado nesta Câmara")

    def _troca_pendente_presidente(self) -> bool:
        return bool(self.e.get("presidenteTemporario")) or (
            not self.S.get("_pinPresidente") and bool(self.S.get("_pinInicialPresidente")))

    def _dados_presidente(self) -> dict:
        return {"id": PRESIDENTE, "email": "Painel da Presidência", "nome": "Presidência (painel do plenário)",
                "perfil": "admin", "ativo": True, "troca_de_senha_pendente": self._troca_pendente_presidente()}

    def _dados(self, p: dict) -> dict:
        # sem e-mail no LEGIS: o campo leva o e-mail informado pelo Controle, se houver, ou o nome (só para exibir)
        return {"id": p["id"], "email": self.e["emails"].get(p["id"]) or p["nome"], "nome": p["nome"],
                "perfil": "lider" if p.get("lider") else "parlamentar", "ativo": not self.bloqueado(p["id"]),
                "troca_de_senha_pendente": p["id"] in self.S["_pinsIniciais"], "partido": p.get("partido", "")}

    def _auditar(self, ator: str, acao: str, **args):
        self.registrar(f"controle:{ator}", "ecossistema." + acao, args)

    def _suspensao(self) -> dict:
        x = self.e.get("suspensao")
        if not x:
            return {"suspensa": False, "suspensa_motivo": None, "suspensa_em": None, "suspensao_agendada": False}
        if self.suspensao_agendada():  # o Controle vê que foi aceita, mas ainda não vale
            limite = datetime.fromtimestamp(x["limite"], timezone.utc).isoformat(timespec="seconds")
            return {"suspensa": False, "suspensa_motivo": x["motivo"], "suspensa_em": None, "suspensao_agendada": True,
                    "suspensao_pedida_em": x["em"], "suspensao_limite": limite,
                    "aviso": "Sessão do plenário em curso: a suspensão vale quando a sessão for encerrada."}
        return {"suspensa": True, "suspensa_motivo": x["motivo"], "suspensa_em": x.get("efetivadaEm") or x["em"],
                "suspensao_agendada": False}

    @staticmethod
    def _so_admin(acao: str):
        raise Recusa(409, f"O painel da Presidência é o único administrador da Câmara: não pode ser {acao}.")

    # ------------------------------------------------------------------ operações
    def _perfis(self, ator, uid, corpo):
        return {"sistema": sistema(), "perfis": PERFIS}

    def _organizacoes(self, ator, uid, corpo):
        nome = (self.S.get("casa") or {}).get("nome") or "Câmara Municipal"
        ativos = 1 + sum(1 for p in self.S["parls"] if not self.bloqueado(p["id"]))
        return {"itens": [{"id": int(ORG), "slug": _slug(nome), "nome": nome, "usuarios_ativos": ativos,
                           **self._suspensao()}]}

    def _suspender(self, ator, uid, corpo):
        """Por inadimplência: nenhum login entra (Presidência inclusive) e as sessões abertas param de valer. Nada
        é apagado; os acessos (tokens) ficam guardados e voltam a valer ao reativar, se não tiverem expirado.
        Com o plenário em curso, fica agendada para o encerramento da sessão (no máximo LIMITE_AGENDADA)."""
        motivo = str(corpo.get("motivo") or "").strip()
        if not 5 <= len(motivo) <= 300:
            raise Recusa(422, "Informe o motivo da suspensão (5 a 300 caracteres)")
        if self.e.get("suspensao"):
            raise Recusa(409, "A Câmara já está suspensa" if self.suspensa() else "A suspensão já está agendada")
        self.e["suspensao"] = {"motivo": motivo, "em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ator": ator[:80]}
        agendada = bool(self.sessao_em_curso())
        if agendada:
            self.e["suspensao"].update(agendada=True, limite=int(time.time()) + LIMITE_AGENDADA)
        self._auditar(ator, "suspender", motivo=motivo, agendada=agendada)
        self.confirmar()
        return {"id": int(ORG), **self._suspensao()}

    def _reativar(self, ator, uid, corpo):
        if not self.e.get("suspensao"):
            raise Recusa(409, "A Câmara não está suspensa")
        motivo = str((corpo or {}).get("motivo") or "").strip()[:300]
        agendada = self.suspensao_agendada()
        self.e["suspensao"] = None
        self._auditar(ator, "reativar", **({"motivo": motivo} if motivo else {}), cancelouAgendada=agendada)
        self.confirmar()
        return {"id": int(ORG), **self._suspensao()}

    def _usuarios(self, ator, uid, corpo):
        parls = sorted(self.S["parls"], key=lambda p: _chave_nome(p["nome"]))
        return {"itens": [self._dados_presidente()] + [self._dados(p) for p in parls]}

    def _criar(self, ator, uid, corpo):
        perfil = corpo.get("perfil")
        if perfil not in PERFIS:
            raise Recusa(422, "Perfil inválido")
        if perfil == "admin":
            raise Recusa(409, "O painel da Presidência é uma conta única nesta Câmara e já existe: "
                              "use \"redefinir senha\" para dar um PIN novo a ela.")
        nome = " ".join(str(corpo.get("nome") or "").split())
        if not 2 <= len(nome) <= 120:
            raise Recusa(422, "Informe o nome (2 a 120 caracteres)")
        email = str(corpo.get("email") or "").strip().lower()
        if email and (not _EMAIL.fullmatch(email) or len(email) > 254):
            raise Recusa(422, "E-mail inválido")
        partido = " ".join(str(corpo.get("partido") or "").split()).upper()[:30]
        if email and email in self.e["emails"].values():
            raise Recusa(409, "Este e-mail já tem acesso a esta Câmara")
        if any(_chave_nome(p["nome"]) == _chave_nome(nome) for p in self.S["parls"]):
            raise Recusa(409, "Já existe um parlamentar com este nome nesta Câmara")
        p = {"id": self.novo_id(), "nome": nome, "partido": partido, "lider": perfil == "lider", "fotoV": 0, "canal": 0}
        while any(x["id"] == p["id"] for x in self.S["parls"]):
            p["id"] = self.novo_id()
        self.S["parls"].append(p)
        if partido:
            self.S["partidos"].setdefault(partido, "#5b6b86")
        pin = novo_pin()
        self.S["_pins"][p["id"]] = self.hash_pin(pin)
        self.S["_pinsIniciais"][p["id"]] = ""   # troca obrigatória no 1º acesso; o PIN em si não fica guardado
        if email:
            self.e["emails"][p["id"]] = email
        self._auditar(ator, "criar", alvo=p["id"], nome=nome, perfil=perfil)
        self.confirmar()
        return {**self._dados(p), "senha_temporaria": pin}

    def _alterar(self, ator, uid, corpo):
        perfil = corpo.get("perfil")
        if perfil is not None and perfil not in PERFIS:
            raise Recusa(422, "Perfil inválido")
        if uid == PRESIDENTE:
            if perfil not in (None, "admin"):
                self._so_admin("rebaixado")
            return self._dados_presidente()
        p = self._parl(uid)
        if perfil == "admin":
            raise Recusa(409, "Um parlamentar não vira o painel da Presidência (conta única da Câmara).")
        if perfil and (perfil == "lider") != bool(p.get("lider")):
            anterior = "lider" if p.get("lider") else "parlamentar"
            p["lider"] = perfil == "lider"
            self._auditar(ator, "perfil", alvo=uid, de=anterior, para=perfil)
            self.confirmar()
        return self._dados(p)

    def _bloquear(self, ator, uid, corpo):
        if uid == PRESIDENTE:
            self._so_admin("bloqueado")
        p = self._parl(uid)
        if uid not in self.e["bloqueados"]:
            self.e["bloqueados"].append(uid)
        self._revogar("parlamentar", uid)
        self._auditar(ator, "bloquear", alvo=uid, nome=p["nome"])
        self.confirmar()
        return self._dados(p)

    def _liberar(self, ator, uid, corpo):
        if uid == PRESIDENTE:
            return self._dados_presidente()
        p = self._parl(uid)
        self.e["bloqueados"] = [x for x in self.e["bloqueados"] if x != uid]
        self._auditar(ator, "liberar", alvo=uid, nome=p["nome"])
        self.confirmar()
        return self._dados(p)

    def _senha(self, ator, uid, corpo):
        """PIN novo (8 dígitos), devolvido só nesta resposta; troca obrigatória no próximo acesso; derruba as sessões."""
        pin = novo_pin()
        if uid == PRESIDENTE:
            self.S["_pinPresidente"] = self.hash_pin(pin)   # vale mais que PIN_PRESIDENTE e o PIN inicial
            self.S["_pinInicialPresidente"] = ""
            self.e["presidenteTemporario"] = True
            self._revogar("presidente")
            dados = self._dados_presidente()
        else:
            p = self._parl(uid)
            self.S["_pins"][uid] = self.hash_pin(pin)
            self.S["_pinsIniciais"][uid] = ""
            self._revogar("parlamentar", uid)
            dados = self._dados(p)
        self._auditar(ator, "redefinirPin", alvo=uid)
        self.confirmar()
        return {**dados, "senha_temporaria": pin}

    def _excluir(self, ator, uid, corpo):
        if uid == PRESIDENTE:
            self._so_admin("excluído")
        p = self._parl(uid)
        try:
            self.remover_parl(uid)
        except self.erro_regra as e:
            raise Recusa(409, str(e)) from None
        self.e["bloqueados"] = [x for x in self.e["bloqueados"] if x != uid]
        self.e["emails"].pop(uid, None)
        self._auditar(ator, "excluir", alvo=uid, nome=p["nome"])
        self.confirmar()
        return {"id": uid, "excluido": True}
