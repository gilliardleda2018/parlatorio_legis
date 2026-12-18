"""Apuração conforme o Regimento (empate, quórum), quórum fixado na abertura e Host validado no redirecionamento."""
import http.client
import json
import sys
import unittest
from pathlib import Path

import shutil

from apoio import RAIZ, Servidor, TesteComServidor, porta_livre

sys.path.insert(0, str(RAIZ / "server"))
import modelo_cidade  # noqa: E402


class ApuracaoPeloRegimento(TesteComServidor):
    def _cfg(self, **mudancas):
        e = self.s.estado()
        cfg = {**e["cfg"], **mudancas}
        self.ok(self.s.acao(self.P, "configSalvar", casa=e["casa"], cfg=cfg, fases=e["fases"], partidos=e["partidos"]))

    def _votacao_empatada(self, materia):
        s, P, ids = self.s, self.P, self.ids
        tokens = [s.entrar("parlamentar", pid) for pid in ids[:10]]
        for t in tokens:
            self.ok(s.acao(t, "presenca"))
        self.ok(s.acao(P, "votacaoAbrir", materia_id=materia, tipo="nominal", quorum="simples"))
        for k, t in enumerate(tokens):
            self.ok(s.acao(t, "votar", valor="sim" if k < 5 else "nao"))

    def test_1_empate_rejeita_por_padrao(self):
        self.assertEqual((self.s.estado()["cfg"]["empate"], self.s.estado()["cfg"]["quorumSimples"]), ("rejeita", "votos"))
        pauta = self.s.estado()["pauta"]
        self._votacao_empatada(pauta[0]["id"])
        self.ok(self.s.acao(self.P, "votacaoEncerrar"))
        self.assertEqual(self.s.estado()["votacao"]["resultado"], "rejeitada")
        self.ok(self.s.acao(self.P, "votacaoLimpar"))

    def test_2_presidente_desempata(self):
        self._cfg(empate="presidente")
        pauta = self.s.estado()["pauta"]
        self._votacao_empatada(pauta[1]["id"])
        r = self.s.acao(self.P, "votacaoEncerrar")
        self.erro(r, 400, "desempate")
        self.assertEqual(r.get("codigo"), "empate")
        self.assertTrue(self.s.estado()["votacao"]["aberta"])          # nada mudou: segue aberta
        self.ok(self.s.acao(self.P, "votacaoEncerrar", desempate="sim"))
        v = self.s.estado()["votacao"]
        self.assertEqual(v["resultado"], "aprovada")
        self.ok(self.s.acao(self.P, "votacaoLimpar"))
        self._cfg(empate="rejeita")

    def test_4_quorum_fixado_na_abertura(self):
        """Incluir parlamentar durante a votação não muda o quórum: vale o número de membros da abertura."""
        s, P, ids = self.s, self.P, self.ids
        n = len(s.estado()["parls"])
        precisa = n // 2 + 1
        pauta = s.estado()["pauta"]
        self.ok(s.acao(P, "votacaoAbrir", materia_id=pauta[2]["id"], tipo="nominal", quorum="absoluta"))
        for pid in ids[:precisa]:
            self.ok(s.acao(P, "votarPor", pid=pid, valor="sim"))
        for k in range(3):  # com os novos, a maioria absoluta "subiria" se contasse no encerramento
            self.ok(s.acao(P, "parlSalvar", nome=f"Suplente Teste {k}", partido="PSD"))
        self.ok(s.acao(P, "votacaoEncerrar"))
        self.assertEqual(s.estado()["votacao"]["resultado"], "aprovada")
        self.ok(s.acao(P, "votacaoLimpar"))

    def test_3_regra_invalida_recusada(self):
        e = self.s.estado()
        self.erro(self.s.acao(self.P, "configSalvar", casa=e["casa"], cfg={**e["cfg"], "empate": "sorteio"},
                              fases=e["fases"], partidos=e["partidos"]), 400, "apuração")
        self.assertEqual(self.s.estado()["cfg"]["empate"], "rejeita")


class ModeloDaCidade(unittest.TestCase):
    def test_apuracao_no_modelo(self):
        m = modelo_cidade.validar({"uf": "MA", "municipio": "Tuntum",
                                   "regimento": {"apuracao": {"empate": "presidente", "quorumSimples": "presenca"}}})
        self.assertEqual(m["regimento"]["apuracao"], {"empate": "presidente", "quorumSimples": "presenca"})
        self.assertEqual(modelo_cidade.validar({"uf": "MA", "municipio": "Tuntum"})["regimento"]["apuracao"],
                         {"quorumSimples": "votos", "empate": "rejeita"})
        with self.assertRaises(modelo_cidade.ModeloInvalido):
            modelo_cidade.validar({"uf": "MA", "municipio": "Tuntum", "regimento": {"apuracao": {"empate": "x"}}})

    def test_tuntum_valido_e_nao_congelado(self):
        dado = json.loads((RAIZ / "cidades" / "tuntum" / "camara.json").read_text())
        m = modelo_cidade.validar(dado)
        self.assertFalse(m["congelada"])
        self.assertNotIn("congelada", dado.get("_comentario", "").lower().replace("não está congelada", ""))


class LicencaAGPL(unittest.TestCase):
    def test_licenca_e_link_do_codigo(self):
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", (RAIZ / "LICENSE").read_text())
        self.assertIn("Código-fonte (AGPL-3.0)", (RAIZ / "public" / "rodape.js").read_text())
        for f in sorted((RAIZ / "server").glob("*.py")):
            self.assertIn("SPDX-License-Identifier: AGPL-3.0-only", "\n".join(f.read_text().splitlines()[:2]), f.name)


@unittest.skipUnless(shutil.which("openssl"), "openssl ausente")
class HostNoRedirecionamento(unittest.TestCase):
    def test_host_forjado_recusado(self):
        s = Servidor(HTTPS="auto", PORTA_HTTPS=str(porta_livre()))
        try:
            porta_http = s.porta
            for host, esperado in (("camara.local", (301, 302, 308, 200)), ("evil\"><script>", (400,))):
                c = http.client.HTTPConnection("127.0.0.1", porta_http, timeout=10)
                c.putrequest("GET", "/", skip_host=True)
                c.putheader("Host", host)
                c.endheaders()
                r = c.getresponse()
                r.read()
                self.assertIn(r.status, esperado, (host, r.status))
                if r.status in (301, 308):
                    self.assertTrue(r.getheader("Location", "").startswith("https://camara.local:"))
                c.close()
        finally:
            s.parar()


if __name__ == "__main__":
    unittest.main()
