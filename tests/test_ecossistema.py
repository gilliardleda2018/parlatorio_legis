"""Usuários do LEGIS geridos pelo Controle Aggilli (protocolo aggilli-ecossistema-v1, server/ecossistema.py)."""
import base64
import hashlib
import json
import secrets
import sqlite3
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import ed25519  # noqa: E402
from apoio import Servidor  # noqa: E402

SEMENTE = bytes(range(32))
OUTRA = bytes(range(1, 33))


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


CHAVE = b64(ed25519.chave_publica(SEMENTE))


class Ed25519(unittest.TestCase):
    def test_vetor_rfc8032(self):
        sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        pk = ed25519.chave_publica(sk)
        self.assertEqual(pk.hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        sig = ed25519.assinar(sk, b"")
        self.assertEqual(sig.hex(), "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e3970"
                                    "1cf9b46bd25bf5f0595bbe24655141438e7a100b")
        self.assertTrue(ed25519.verificar(pk, b"", sig))
        self.assertFalse(ed25519.verificar(pk, b"x", sig))
        self.assertFalse(ed25519.verificar(pk, b"", sig[:-1] + bytes([sig[-1] ^ 1])))
        self.assertFalse(ed25519.verificar(pk[:31], b"", sig))

    def test_confere_com_cryptography(self):
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ImportError:
            self.skipTest("cryptography não instalado")
        k = Ed25519PrivateKey.generate()
        pub = k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        for m in (b"", b"aggilli", secrets.token_bytes(300)):
            self.assertTrue(ed25519.verificar(pub, m, k.sign(m)))


class Controle:
    """Faz o papel do Controle Aggilli (ecosystem_users.py): assina e chama /v1/ecossistema/..."""

    def __init__(self, base, sistema="legis", semente=SEMENTE):
        self.base, self.sistema, self.semente = base, sistema, semente

    def assinar(self, metodo, caminho, corpo=b"", data=None, nonce=None, ator="admin@aggilli"):
        data = str(int(time.time()) if data is None else data)
        nonce = nonce or secrets.token_urlsafe(18)
        msg = "\n".join(["aggilli-ecossistema-v1", self.sistema, metodo, caminho, data, nonce, ator,
                         hashlib.sha256(corpo).hexdigest()]).encode()
        return {"X-Aggilli-Data": data, "X-Aggilli-Nonce": nonce, "X-Aggilli-Ator": ator,
                "X-Aggilli-Assinatura": b64(ed25519.assinar(self.semente, msg))}

    def __call__(self, metodo, caminho, payload=None, cabecalhos=None, **assinatura):
        corpo = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else b""
        h = cabecalhos if cabecalhos is not None else self.assinar(metodo, "/ecossistema" + caminho, corpo, **assinatura)
        if corpo:
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.base + "/v1/ecossistema" + caminho, corpo or None, h, method=metodo)
        try:
            with urllib.request.urlopen(r, timeout=30) as x:
                return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


class SemChave(unittest.TestCase):
    def test_sem_chave_tudo_404(self):
        s = Servidor()
        try:
            c = Controle(s.base)
            self.assertEqual(c("GET", "/perfis")[0], 404)
            self.assertEqual(c("GET", "/organizacoes")[0], 404)
            self.assertEqual(c("DELETE", "/organizacoes/1/usuarios/presidente")[0], 404)
            self.assertEqual(c("PATCH", "/organizacoes/1/usuarios/presidente", {"perfil": "admin"})[0], 404)
        finally:
            s.parar()


class ApiDoEcossistema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = Servidor(CONTROLE_ECOSSISTEMA_CHAVE=CHAVE)
        cls.c = Controle(cls.s.base)
        cls.P = cls.s.entrar("presidente")
        cls.ids = [p["id"] for p in cls.s.estado()["parls"]]

    @classmethod
    def tearDownClass(cls):
        cls.s.parar()

    def eventos(self, prefixo="ecossistema."):
        with sqlite3.connect(self.s.dir.name + "/teste.db") as b:
            linhas = b.execute("select autor, acao, args from eventos where acao like ? order by id", (prefixo + "%",)).fetchall()
        b.close()
        return linhas

    # ---------------------------------------------------------------- assinatura
    def test_assinatura_invalida_janela_e_nonce(self):
        self.assertEqual(self.c("GET", "/perfis")[0], 200)
        self.assertEqual(Controle(self.s.base, semente=OUTRA)("GET", "/perfis"), (401, {"detail": "Assinatura do Controle inválida"}))
        self.assertEqual(Controle(self.s.base, sistema="mg")("GET", "/perfis")[0], 401)   # assinado para outro sistema
        self.assertEqual(self.c("GET", "/perfis", data=int(time.time()) - 300)[0], 401)
        self.assertEqual(self.c("GET", "/perfis", data=int(time.time()) + 300)[0], 401)
        self.assertEqual(self.c("GET", "/perfis", cabecalhos={})[0], 401)
        self.assertEqual(self.c("GET", "/perfis", nonce="curto")[0], 401)
        self.assertEqual(self.c("GET", "/perfis", ator="nome com espaço")[0], 401)
        h = self.c.assinar("GET", "/ecossistema/perfis")
        self.assertEqual(self.c("GET", "/perfis", cabecalhos=dict(h))[0], 200)
        self.assertEqual(self.c("GET", "/perfis", cabecalhos=dict(h)), (401, {"detail": "Pedido repetido"}))
        # corpo trocado depois de assinado
        h = self.c.assinar("POST", "/ecossistema/organizacoes/1/usuarios", json.dumps({"nome": "A"}).encode())
        st, _ = self.c("POST", "/organizacoes/1/usuarios", {"nome": "B", "perfil": "parlamentar"}, cabecalhos=h)
        self.assertEqual(st, 401)
        # caminho trocado (assinou /perfis, pediu /organizacoes)
        self.assertEqual(self.c("GET", "/organizacoes", cabecalhos=self.c.assinar("GET", "/ecossistema/perfis"))[0], 401)

    def test_query_entra_na_assinatura(self):
        st, r = self.c("GET", "/perfis?x=1")
        self.assertEqual(st, 200, r)
        h = self.c.assinar("GET", "/ecossistema/perfis")
        self.assertEqual(self.c("GET", "/perfis?x=1", cabecalhos=h)[0], 401)

    def test_corpo_grande_e_rotas_inexistentes(self):
        st, _ = self.c("POST", "/organizacoes/1/suspender", {"motivo": "x" * 17000})
        self.assertEqual(st, 413)
        self.assertEqual(self.c("GET", "/nada")[0], 404)
        self.assertEqual(self.c("POST", "/perfis")[0], 405)
        self.assertEqual(self.c("GET", "/organizacoes/2/usuarios")[0], 404)
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios/naoexiste/bloquear")[0], 404)

    # ---------------------------------------------------------------- rotas
    def test_perfis_e_organizacao(self):
        st, r = self.c("GET", "/perfis")
        self.assertEqual(r["sistema"], "legis")
        self.assertEqual(set(r["perfis"]), {"admin", "lider", "parlamentar"})
        st, r = self.c("GET", "/organizacoes")
        self.assertEqual(st, 200)
        self.assertEqual(len(r["itens"]), 1)
        org = r["itens"][0]
        self.assertEqual(org["id"], 1)
        self.assertEqual(org["nome"], self.s.estado()["casa"]["nome"])
        self.assertFalse(org["suspensa"])
        self.assertGreaterEqual(org["usuarios_ativos"], 2)

    def test_lista_presidencia_e_parlamentares(self):
        st, r = self.c("GET", "/organizacoes/1/usuarios")
        self.assertEqual(st, 200)
        itens = {u["id"]: u for u in r["itens"]}
        self.assertEqual(itens["presidente"]["perfil"], "admin")
        for pid in self.ids:
            self.assertIn(pid, itens)
            self.assertIn(itens[pid]["perfil"], ("parlamentar", "lider"))
        self.assertTrue(all(set(u) >= {"id", "email", "nome", "perfil", "ativo", "troca_de_senha_pendente"} for u in r["itens"]))
        self.assertNotIn("pin", json.dumps(r).lower().replace("presidente", ""))

    def test_criar_entrar_bloquear_liberar_redefinir_excluir(self):
        st, r = self.c("POST", "/organizacoes/1/usuarios", {"email": "Nova.Vereadora@camara.leg.br", "nome": "  Nova   Vereadora ",
                                                             "perfil": "lider", "partido": "pt"})
        self.assertEqual(st, 201, r)
        pid, pin = r["id"], r["senha_temporaria"]
        self.assertRegex(pin, r"^\d{8}$")
        self.assertEqual((r["nome"], r["email"], r["perfil"], r["ativo"], r["troca_de_senha_pendente"]),
                         ("Nova Vereadora", "nova.vereadora@camara.leg.br", "lider", True, True))
        p = next(x for x in self.s.estado()["parls"] if x["id"] == pid)
        self.assertTrue(p["lider"])
        self.assertNotIn("email", p)                        # o e-mail não vai para as telas públicas
        self.assertNotIn(pid, self.s.req("/api/pins-iniciais", token=self.P)["pins"])   # o PIN não fica guardado
        # repetidos
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios", {"email": "nova.vereadora@camara.leg.br", "nome": "Outra",
                                                                     "perfil": "parlamentar"})[0], 409)
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios", {"nome": "nova vereadora", "perfil": "parlamentar"})[0], 409)
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios", {"nome": "X", "perfil": "parlamentar"})[0], 422)
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios", {"nome": "Fulano", "perfil": "chefe"})[0], 422)
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios", {"nome": "Fulano", "perfil": "parlamentar", "email": "x"})[0], 422)
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios", {"nome": "Fulano", "perfil": "admin"})[0], 409)
        # entra com o PIN dado pelo Controle e é obrigada a trocar
        e = self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid, "pin": pin})
        self.assertTrue(e["ator"]["deveTrocar"])
        self.assertTrue(self.s.req("/api/trocar-pin", {"atual": pin, "novo": "482617"}, e["token"]).get("ok"))
        tok = e["token"]
        self.assertTrue(self.s.req("/api/acao", {"nome": "presenca", "args": {}}, tok).get("ok"))
        # perfil
        st, r = self.c("PATCH", f"/organizacoes/1/usuarios/{pid}", {"perfil": "parlamentar"})
        self.assertEqual((st, r["perfil"]), (200, "parlamentar"))
        self.assertEqual(self.c("PATCH", f"/organizacoes/1/usuarios/{pid}", {"perfil": "admin"})[0], 409)
        self.assertEqual(self.c("PATCH", f"/organizacoes/1/usuarios/{pid}", {"perfil": "x"})[0], 422)
        # bloquear derruba a sessão e impede o login (com aviso), liberar devolve
        st, r = self.c("POST", f"/organizacoes/1/usuarios/{pid}/bloquear")
        self.assertEqual((st, r["ativo"]), (200, False))
        self.assertEqual(self.s.req("/api/acao", {"nome": "presenca", "args": {}}, tok)["HTTP"], 401)
        r = self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid, "pin": "482617"})
        self.assertEqual((r["HTTP"], r["codigo"]), (403, "bloqueado"))
        st, r = self.c("POST", f"/organizacoes/1/usuarios/{pid}/liberar")
        self.assertEqual((st, r["ativo"]), (200, True))
        self.assertIn("token", self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid, "pin": "482617"}))
        # redefinir PIN: novo PIN uma vez, o antigo para de valer, troca obrigatória
        st, r = self.c("POST", f"/organizacoes/1/usuarios/{pid}/senha")
        self.assertEqual(st, 200)
        novo = r["senha_temporaria"]
        self.assertTrue(r["troca_de_senha_pendente"])
        self.assertEqual(self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid, "pin": "482617"})["HTTP"], 403)
        self.assertTrue(self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid, "pin": novo})["ator"]["deveTrocar"])
        # excluir
        st, r = self.c("DELETE", f"/organizacoes/1/usuarios/{pid}")
        self.assertEqual((st, r), (200, {"id": pid, "excluido": True}))
        self.assertNotIn(pid, [x["id"] for x in self.s.estado()["parls"]])
        self.assertEqual(self.c("DELETE", f"/organizacoes/1/usuarios/{pid}")[0], 404)
        # auditoria: ator do Controle, nunca o PIN
        ev = self.eventos()
        acoes = [a for _, a, _ in ev]
        for a in ("criar", "perfil", "bloquear", "liberar", "redefinirPin", "excluir"):
            self.assertIn("ecossistema." + a, acoes)
        self.assertTrue(all(autor == "controle:admin@aggilli" for autor, _, _ in ev))
        texto = json.dumps(ev)
        self.assertNotIn(pin, texto)
        self.assertNotIn(novo, texto)

    def test_presidencia_e_o_ultimo_admin(self):
        for metodo, caminho, corpo in (("POST", "/bloquear", None), ("DELETE", "", None), ("PATCH", "", {"perfil": "parlamentar"})):
            st, r = self.c(metodo, "/organizacoes/1/usuarios/presidente" + caminho, corpo)
            self.assertEqual(st, 409, (metodo, caminho, r))
            self.assertIn("único administrador", r["detail"])
        self.assertEqual(self.c("POST", "/organizacoes/1/usuarios/presidente/liberar")[0], 200)
        self.assertIn("token", self.s.req("/api/entrar", {"papel": "presidente", "pin": self.s.pins[("presidente", None)]}))

    def test_redefinir_pin_da_presidencia(self):
        st, r = self.c("POST", "/organizacoes/1/usuarios/presidente/senha")
        self.assertEqual(st, 200)
        pin = r["senha_temporaria"]
        self.assertTrue(r["troca_de_senha_pendente"])
        antigo = self.s.pins[("presidente", None)]
        self.assertEqual(self.s.req("/api/entrar", {"papel": "presidente", "pin": antigo})["HTTP"], 403)
        self.assertEqual(self.s.req("/api/eu", token=type(self).P)["ator"], None)   # a sessão aberta caiu
        e = self.s.req("/api/entrar", {"papel": "presidente", "pin": pin})
        self.assertTrue(e["ator"]["deveTrocar"])
        self.assertTrue(self.s.req("/api/trocar-pin", {"atual": pin, "novo": antigo}, e["token"]).get("ok"))
        self.assertFalse(next(u for u in self.c("GET", "/organizacoes/1/usuarios")[1]["itens"] if u["id"] == "presidente")
                         ["troca_de_senha_pendente"])
        type(self).P = e["token"]

    def _sem_sessao_em_curso(self):
        """Encerra a sessão atual (arquiva) para que nada esteja em curso no plenário."""
        r = self.s.acao(self.s.entrar("presidente"), "sessaoEncerrar", proximoTitulo="Próxima Sessão Ordinária")
        self.assertTrue(r.get("ok"), r)

    def test_suspensao_agendada_com_sessao_em_curso(self):
        """Com o plenário em curso, a suspensão espera o encerramento da sessão (decisão da Aggilli)."""
        self._sem_sessao_em_curso()
        P = self.s.entrar("presidente")
        pid = self.ids[5]
        tok = self.s.entrar("parlamentar", pid)
        self.assertTrue(self.s.acao(P, "presenca", pid=pid, presente=True).get("ok"))   # sessão em curso
        pauta = self.s.estado()["pauta"]
        self.assertTrue(self.s.acao(P, "votacaoAbrir", materia_id=pauta[0]["id"], tipo="nominal", quorum="simples").get("ok"))
        st, r = self.c("POST", "/organizacoes/1/suspender", {"motivo": "Fatura de dezembro em aberto"})
        self.assertEqual(st, 200, r)
        self.assertFalse(r["suspensa"])
        self.assertTrue(r["suspensao_agendada"])
        self.assertTrue(r["suspensao_limite"])
        self.assertEqual(self.c("POST", "/organizacoes/1/suspender", {"motivo": "de novo"})[0], 409)
        # a votação segue: o parlamentar vota, a Presidência encerra e apura
        self.assertTrue(self.s.acao(tok, "votar", valor="sim").get("ok"))
        self.assertTrue(self.s.acao(P, "votacaoEncerrar").get("ok"))
        self.assertTrue(self.s.acao(P, "votacaoLimpar").get("ok"))
        self.assertIn("token", self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid,
                                                          "pin": self.s.pins[("parlamentar", pid)]}))
        # encerrar a sessão efetiva a suspensão
        self.assertTrue(self.s.acao(P, "sessaoEncerrar", proximoTitulo="Sessão seguinte").get("ok"))
        org = self.c("GET", "/organizacoes")[1]["itens"][0]
        self.assertTrue(org["suspensa"])
        self.assertFalse(org["suspensao_agendada"])
        self.assertEqual(self.s.req("/api/acao", {"nome": "presenca", "args": {}}, tok)["codigo"], "suspensa")
        acoes = [a for _, a, _ in self.eventos()]
        self.assertIn("ecossistema.suspensao_efetivada", acoes)
        st, r = self.c("POST", "/organizacoes/1/reativar", {"motivo": "Pagamento confirmado"})
        self.assertEqual((st, r["suspensa"]), (200, False))

    def test_reativar_cancela_suspensao_agendada(self):
        self._sem_sessao_em_curso()
        P = self.s.entrar("presidente")
        self.assertTrue(self.s.acao(P, "presenca", pid=self.ids[6], presente=True).get("ok"))
        self.assertTrue(self.c("POST", "/organizacoes/1/suspender", {"motivo": "Fatura em aberto"})[1]["suspensao_agendada"])
        st, r = self.c("POST", "/organizacoes/1/reativar")
        self.assertEqual((st, r["suspensa"], r["suspensao_agendada"]), (200, False, False))
        self.assertTrue(self.s.acao(P, "sessaoEncerrar", proximoTitulo="Outra sessão").get("ok"))
        self.assertFalse(self.c("GET", "/organizacoes")[1]["itens"][0]["suspensa"])

    def test_suspensao_por_inadimplencia(self):
        self._sem_sessao_em_curso()   # sem sessão em curso a suspensão vale na hora
        pid = self.ids[3]
        tok_parl = self.s.entrar("parlamentar", pid)
        pin_parl = self.s.pins[("parlamentar", pid)]
        tok_pres = self.s.entrar("presidente")
        parls_antes = self.s.estado()["parls"]
        self.assertEqual(self.c("POST", "/organizacoes/1/suspender", {"motivo": "abc"})[0], 422)
        st, r = self.c("POST", "/organizacoes/1/suspender", {"motivo": "Fatura de novembro em aberto"})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["suspensa"])
        self.assertEqual(r["suspensa_motivo"], "Fatura de novembro em aberto")
        try:
            self.assertEqual(self.c("POST", "/organizacoes/1/suspender", {"motivo": "de novo"})[0], 409)
            org = self.c("GET", "/organizacoes")[1]["itens"][0]
            self.assertTrue(org["suspensa"])
            self.assertTrue(org["suspensa_em"])
            aviso = "Acesso suspenso por pendência financeira; fale com a Aggilli."
            # PIN certo: aviso claro em vez de "PIN incorreto"; PIN errado continua "PIN incorreto"
            for papel, p, pin in (("presidente", None, self.s.pins[("presidente", None)]), ("parlamentar", pid, pin_parl)):
                r = self.s.req("/api/entrar", {"papel": papel, "pid": p, "pin": pin})
                self.assertEqual((r["HTTP"], r["erro"], r["codigo"]), (403, aviso, "suspensa"))
            self.assertEqual(self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid, "pin": "9182"})["erro"], "PIN incorreto.")
            # as sessões abertas param, com o mesmo aviso
            for tok in (tok_parl, tok_pres):
                r = self.s.req("/api/acao", {"nome": "presenca", "args": {}}, tok)
                self.assertEqual((r["HTTP"], r["codigo"]), (403, "suspensa"))
                self.assertEqual(self.s.req("/api/eu", token=tok), {"ator": None, "codigo": "suspensa", "erro": aviso})
            self.assertEqual(self.s.req("/api/pins-iniciais", token=tok_pres)["HTTP"], 403)
            # nada foi apagado e as telas públicas seguem no ar
            self.assertEqual(self.s.estado()["parls"], parls_antes)
            self.assertEqual(len(self.c("GET", "/organizacoes/1/usuarios")[1]["itens"]), len(parls_antes) + 1)
        finally:
            st, r = self.c("POST", "/organizacoes/1/reativar")
        self.assertEqual((st, r["suspensa"]), (200, False))
        self.assertEqual(self.c("POST", "/organizacoes/1/reativar")[0], 409)
        # reativar devolve exatamente o acesso anterior: as mesmas sessões e PINs
        self.assertTrue(self.s.req("/api/acao", {"nome": "presenca", "args": {}}, tok_parl).get("ok"))
        self.assertEqual(self.s.req("/api/eu", token=tok_pres)["ator"]["papel"], "presidente")
        self.assertIn("token", self.s.req("/api/entrar", {"papel": "parlamentar", "pid": pid, "pin": pin_parl}))
        acoes = [a for _, a, _ in self.eventos()]
        self.assertIn("ecossistema.suspender", acoes)
        self.assertIn("ecossistema.reativar", acoes)

    def test_excluir_quem_esta_com_a_palavra(self):
        pid = self.ids[7]
        self.s.req("/api/acao", {"nome": "chamar", "args": {"pid": pid}}, type(self).P)
        if (self.s.estado().get("orador") or {}).get("pid") != pid:
            self.skipTest("não foi possível dar a palavra")
        st, r = self.c("DELETE", f"/organizacoes/1/usuarios/{pid}")
        self.assertEqual(st, 409, r)
        self.assertIn(pid, [x["id"] for x in self.s.estado()["parls"]])
        self.s.req("/api/acao", {"nome": "encerrar", "args": {}}, type(self).P)


class IdPorCamara(unittest.TestCase):
    def test_id_proprio_nao_aceita_pedido_de_outra_camara(self):
        s = Servidor(CONTROLE_ECOSSISTEMA_CHAVE=CHAVE, LEGIS_ECOSSISTEMA_ID="legis-tuntum")
        try:
            self.assertEqual(Controle(s.base)("GET", "/perfis")[0], 401)
            st, r = Controle(s.base, sistema="legis-tuntum")("GET", "/perfis")
            self.assertEqual((st, r["sistema"]), (200, "legis-tuntum"))
        finally:
            s.parar()


if __name__ == "__main__":
    unittest.main()
