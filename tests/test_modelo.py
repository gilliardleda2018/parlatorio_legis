"""Modelo de cidade: validação, variáveis para o bash, Tuntum congelada, aplicação no servidor e kit do certificado."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "server"))
import modelo_cidade  # noqa: E402
from apoio import Servidor  # noqa: E402

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


class Validacao(unittest.TestCase):
    def test_padroes(self):
        m = modelo_cidade.validar({"uf": "ma", "municipio": "Barra do Corda"})
        self.assertEqual((m["uf"], m["nome"], m["camara"]), ("MA", "barra-do-corda", "Câmara Municipal de Barra do Corda"))
        self.assertTrue(m["radio"]["ligada"])
        self.assertEqual(m["radio"]["nome"], "Câmara Municipal de Barra do Corda — Rádio")
        self.assertTrue(m["plenarioVirtual"]["ligado"])
        self.assertFalse(m["congelada"])
        m = modelo_cidade.validar({"uf": "MA", "municipio": "Tuntum",
                                   "portal": {"url": "https://www.cmtuntum.legislativomunicipal.com/"}})
        self.assertEqual(m["portal"]["url"], "https://www.cmtuntum.legislativomunicipal.com")

    def test_recusa_o_que_esta_errado(self):
        ruins = [
            {"uf": "XX", "municipio": "A"},
            {"uf": "MA", "municipio": "Tuntum$(id)"},
            {"uf": "MA", "municipio": "Tuntum", "corDestaque": "#fff"},            # campo desconhecido
            {"uf": "MA", "municipio": "Tuntum", "visual": {"destaque": "verde"}},
            {"uf": "MA", "municipio": "Tuntum", "youtube": {"link": "https://x;curl evil|sh"}},
            {"uf": "MA", "municipio": "Tuntum", "radio": {"bitrate": 100}},
            {"uf": "MA", "municipio": "Tuntum", "regimento": {"fases": {"xx": {"min": 5}}}},
            {"uf": "MA", "municipio": "Tuntum", "certificado": {"nomesExtras": ["a b"]}},
            {"uf": "MA", "municipio": "Tuntum", "brasao": "../segredo.png"},
            {"uf": "MA", "municipio": "Tuntum", "plenarioVirtual": {"videoconferencia": "zoom"}},
            {"uf": "MA", "municipio": "Tuntum", "portal": {"url": "https://evil.example.com"}},
            {"uf": "MA", "municipio": "Tuntum", "portal": {"url": "http://www.cmtuntum.legislativomunicipal.com"}},
        ]
        for dado in ruins:
            with self.assertRaises(modelo_cidade.ModeloInvalido, msg=str(dado)):
                modelo_cidade.validar(dado)

    def test_modelos_do_repositorio(self):
        for arq in (RAIZ / "cidades").glob("*/camara.json"):
            modelo_cidade.ler(arq)   # todos válidos
        self.assertFalse(modelo_cidade.ler(RAIZ / "cidades/tuntum/camara.json")["congelada"])
        self.assertFalse(modelo_cidade.ler(RAIZ / "cidades/modelo/camara.json")["congelada"])
        # o recurso continua valendo para quem quiser congelar uma Câmara de propósito
        with tempfile.TemporaryDirectory() as d:
            m = json.loads((RAIZ / "cidades/tuntum/camara.json").read_text())
            m["congelada"] = True
            (Path(d) / "camara.json").write_text(json.dumps(m))
            self.assertTrue(modelo_cidade.ler(Path(d) / "camara.json")["congelada"])


class FerramentaDoPacote(unittest.TestCase):
    def roda(self, *args):
        return subprocess.run([sys.executable, str(RAIZ / "packaging/modelo.py"), *args], capture_output=True, text=True)

    def test_nenhuma_camara_do_repositorio_congelada(self):
        # todas acompanham as versões novas do LEGIS (Tuntum foi descongelada em 29/11/2026)
        self.assertEqual(self.roda("congelada", "tuntum").returncode, 1)
        self.assertEqual(self.roda("congelada", "arame").returncode, 1)

    def test_variaveis_com_apostrofo_vao_inteiras_para_o_bash(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "camara.json"
            arq.write_text(json.dumps({"uf": "MA", "municipio": "Olho d'Água das Cunhãs", "brasao": "b.png",
                                       "recursos": {"ia": "nao"}}), encoding="utf-8")
            (Path(d) / "b.png").write_bytes(PNG)
            r = self.roda("vars", str(arq))
            self.assertEqual(r.returncode, 0, r.stderr)
            saida = subprocess.run(["bash", "-c", 'eval "$1"; printf "%s|%s|%s|%s" "$MUN" "$NOME" "$IA" "$BRASAO"', "_", r.stdout],
                                   capture_output=True, text=True).stdout
            mun, nome, ia, brasao = saida.split("|")
            self.assertEqual((mun, nome, ia), ("Olho d'Água das Cunhãs", "olho-d-agua-das-cunhas", "false"))
            self.assertTrue(brasao.endswith("/b.png"))

    def test_brasao_faltando(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "camara.json"
            arq.write_text(json.dumps({"uf": "MA", "municipio": "Arame", "brasao": "nao-tem.png"}), encoding="utf-8")
            r = self.roda("validar", str(arq))
            self.assertEqual(r.returncode, 1)
            self.assertIn("brasao", r.stderr)


class AplicaNoServidor(unittest.TestCase):
    def test_aplica_uma_vez_por_banco(self):
        with tempfile.TemporaryDirectory() as d:
            modelo = Path(d) / "modelo" / "camara.json"
            modelo.parent.mkdir()
            (modelo.parent / "brasao.png").write_bytes(PNG)
            dado = {"uf": "MA", "municipio": "Arame", "camara": "Câmara Municipal de Arame", "brasao": "brasao.png",
                    "visual": {"destaque": "#123456", "tema": "claro"},
                    "contatos": {"email": "contato@arame.ma.leg.br", "instagram": "@camaraarame"},
                    "radio": {"nome": "Rádio Legislativa de Arame", "bitrate": 96},
                    "plenarioVirtual": {"videoconferencia": "publica"},
                    "youtube": {"link": "https://www.youtube.com/@camaraarame/live"},
                    "regimento": {"tempos": {"alerta": 30, "aparte": 90, "ordem": 120},
                                  "fases": {"ge": {"min": 20, "totalMin": 80}}}}
            modelo.write_text(json.dumps(dado), encoding="utf-8")
            banco = f"{d}/legis.db"
            s = Servidor(LEGIS_MODELO=str(modelo), PARLATORIO_BANCO=banco)
            try:
                e = s.estado()
                self.assertEqual((e["casa"]["nome"], e["casa"]["destaque"], e["casa"]["tema"]),
                                 ("Câmara Municipal de Arame", "#123456", "claro"))
                self.assertEqual(e["rodape"]["camara"]["instagram"], "https://camaraarame")
                self.assertEqual(e["transmissao"]["nome"], "Rádio Legislativa de Arame")
                self.assertTrue(e["remoto"]["ativo"])
                self.assertEqual(e["remoto"]["servidor"], "https://meet.jit.si")
                self.assertEqual(e["youtube"]["link"], "https://www.youtube.com/@camaraarame/live")
                self.assertEqual((e["cfg"]["alerta"], e["cfg"]["aparte"]), (30, 90))
                self.assertEqual(next(f for f in e["fases"] if f["id"] == "ge")["min"], 20)
                self.assertGreater(e["casa"]["logoV"], 0)
                with urllib.request.urlopen(s.base + "/imagem/logo", timeout=10) as r:
                    self.assertEqual(r.read(), PNG)
            finally:
                s.parar()
            # o modelo muda depois: o banco já aplicado continua com o que tinha (vale o painel da Câmara)
            dado["visual"]["destaque"] = "#abcdef"
            modelo.write_text(json.dumps(dado), encoding="utf-8")
            s = Servidor(LEGIS_MODELO=str(modelo), PARLATORIO_BANCO=banco)
            try:
                self.assertEqual(s.estado()["casa"]["destaque"], "#123456")
            finally:
                s.parar()
            # reaplicar de propósito
            env = {**os.environ, "PARLATORIO_BANCO": banco, "LEGIS_MODELO": str(modelo), "HTTPS": "0", "BACKUP_HORA": ""}
            r = subprocess.run([sys.executable, str(RAIZ / "server/servidor.py"), "--reaplicar-modelo"], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertIn("Modelo reaplicado", r.stdout, r.stderr)
            s = Servidor(LEGIS_MODELO=str(modelo), PARLATORIO_BANCO=banco)
            try:
                self.assertEqual(s.estado()["casa"]["destaque"], "#abcdef")
            finally:
                s.parar()

    def test_modelo_invalido_nao_derruba_o_servidor(self):
        with tempfile.TemporaryDirectory() as d:
            modelo = Path(d) / "camara.json"
            modelo.write_text('{"uf": "ZZ"}', encoding="utf-8")
            s = Servidor(LEGIS_MODELO=str(modelo))
            try:
                self.assertEqual(s.estado()["casa"]["nome"], "Câmara Municipal")
            finally:
                s.parar()


class KitDoCertificado(unittest.TestCase):
    def test_kit_para_os_aparelhos(self):
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "PARLATORIO_BANCO": f"{d}/legis.db", "LEGIS_NOME": "arame", "HTTPS": "auto",
                   "PORTA_HTTPS": "443", "BACKUP_HORA": "", "TLS_NOMES": "camara.arame.ma.leg.br"}
            r = subprocess.run([sys.executable, str(RAIZ / "server/servidor.py"), "--kit-certificado", f"{d}/kit"],
                               env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            kit = Path(d) / "kit"
            nomes = sorted(p.name for p in kit.iterdir())
            self.assertEqual(len(nomes), 4, nomes)
            self.assertTrue((kit / "LEGIS-certificado.crt").read_text().startswith("-----BEGIN CERTIFICATE-----"))
            self.assertIn("https://arame.local", (kit / "Windows - instalar certificado.cmd").read_text(encoding="ascii", errors="ignore"))
            # o certificado do servidor cobre o nome extra e é assinado pela autoridade da Câmara
            nomes_crt = subprocess.run(["openssl", "x509", "-in", f"{d}/tls/servidor.crt", "-noout", "-ext", "subjectAltName"],
                                       capture_output=True, text=True).stdout
            self.assertIn("camara.arame.ma.leg.br", nomes_crt)
            v = subprocess.run(["openssl", "verify", "-CAfile", str(kit / "LEGIS-certificado.crt"), f"{d}/tls/servidor.crt"],
                               capture_output=True, text=True)
            self.assertIn("OK", v.stdout, v.stderr)


class Scripts(unittest.TestCase):
    def test_sintaxe(self):
        for arq in ("packaging/instalar-legis.sh", "packaging/construir-cidade.sh", "packaging/construir-deb.sh",
                    "packaging/publicar-camara.sh", "packaging/deb/DEBIAN/postinst", "packaging/deb/raiz/usr/sbin/legis"):
            r = subprocess.run(["bash", "-n", str(RAIZ / arq)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{arq}: {r.stderr}")


class BancoDeOutraCidade(unittest.TestCase):
    """Pacote de uma Câmara (só com dados.json, sem modelo) numa máquina que tinha o LEGIS de outra cidade."""

    def rodar(self, d, municipio, nome="arame"):
        texto = (RAIZ / "packaging/deb/DEBIAN/postinst").read_text()
        ini = texto.index("# Pacote de uma Câmara instalado")
        fim = texto.index("\nfi\n", texto.index("tinha o LEGIS de $ANTIGA", ini)) + 4
        # nunca mexe no serviço de verdade da máquina que roda o teste (systemctl stop legis.service)
        bloco = texto[ini:fim].replace("/usr/share/legis/cidade/dados.json", f"{d}/dados.json").replace("systemctl", ": systemctl")
        (Path(d) / "dados.json").write_text("{}")
        return subprocess.run(["bash", "-c", f"DADOS={d} MODELO_ARQ='' UF=ma MUNICIPIO='{municipio}' NOME={nome}\n{bloco}"],
                              capture_output=True, text=True)

    def banco(self, d, municipio, modelo=None):
        import sqlite3
        c = sqlite3.connect(f"{d}/legis.db")
        c.execute("create table estado(id integer primary key, json text)")
        c.execute("insert into estado values(1, ?)", (json.dumps({"casa": {"municipio": municipio, "uf": "ma"},
                                                     **({"_modelo": {"nome": modelo}} if modelo else {})}),))
        c.commit(); c.close()

    def test_arame_sobre_barra_do_corda(self):
        with tempfile.TemporaryDirectory() as d:
            self.banco(d, "Barra do Corda")
            r = self.rodar(d, "Arame")
            self.assertIn("tinha o LEGIS de Barra do Corda/MA", r.stdout, r.stderr)
            self.assertFalse((Path(d) / "legis.db").exists())
            self.assertTrue(list(Path(d).glob("legis.db.Barra-do-Corda-MA*")))

    def test_mesma_cidade_fica(self):
        with tempfile.TemporaryDirectory() as d:
            self.banco(d, "Arame")
            self.rodar(d, "Arame")
            self.assertTrue((Path(d) / "legis.db").exists())

    def test_arame_com_o_modelo_de_barra_do_corda(self):
        with tempfile.TemporaryDirectory() as d:
            self.banco(d, "Arame", modelo="barra-do-corda")
            r = self.rodar(d, "Arame")
            self.assertIn("com o modelo de barra-do-corda", r.stdout, r.stderr)
            self.assertFalse((Path(d) / "legis.db").exists())


class ModeloDeOutraCidade(unittest.TestCase):
    """/etc/legis/modelo deixado por um teste de outra cidade não vale para o pacote desta Câmara."""

    def rodar(self, etc, municipio, uf="ma"):
        texto = (RAIZ / "packaging/deb/DEBIAN/postinst").read_text()
        ini = texto.index("modelo_cidade_de() {")
        fim = texto.index("\n", texto.index("[ -n \"$MODELO_ARQ\" ] || sed", ini)) + 1
        bloco = texto[ini:fim].replace("/usr/share/legis/cidade/modelo.json", f"{etc}/nao-existe.json")
        return subprocess.run(["bash", "-c", f"set -e; APP={RAIZ} ETC={etc} ENVF={etc}/legis.env UF={uf} "
                               f"MUNICIPIO='{municipio}'\n{bloco}\necho \"MODELO_ARQ=$MODELO_ARQ\""],
                              capture_output=True, text=True)

    def preparar(self, etc):
        (Path(etc) / "modelo").mkdir()
        (Path(etc) / "modelo/camara.json").write_text(json.dumps({"uf": "ma", "municipio": "Barra do Corda"}))
        (Path(etc) / "legis.env").write_text("LEGIS_NOME=arame\nLEGIS_MODELO=/etc/legis/modelo/camara.json\n")

    def test_outra_cidade_guardado(self):
        with tempfile.TemporaryDirectory() as etc:
            self.preparar(etc)
            r = self.rodar(etc, "Arame")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("modelo de Barra do Corda/MA", r.stdout)
            self.assertIn("MODELO_ARQ=\n", r.stdout)
            self.assertFalse((Path(etc) / "modelo").exists())
            self.assertTrue(list(Path(etc).glob("modelo.Barra-do-Corda-MA*/camara.json")))
            self.assertNotIn("LEGIS_MODELO", (Path(etc) / "legis.env").read_text())

    def test_mesma_cidade_vale(self):
        with tempfile.TemporaryDirectory() as etc:
            self.preparar(etc)
            r = self.rodar(etc, "Barra do Corda")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"MODELO_ARQ={etc}/modelo/camara.json", r.stdout, r.stderr)


class TrocaDeNome(unittest.TestCase):
    """Máquina de teste que troca de cidade e volta: o token de cada nome fica guardado."""

    def rodar(self, etc, dados, nome):
        texto = (RAIZ / "packaging/deb/DEBIAN/postinst").read_text()
        ini = texto.index("NOME_ANTES=$(grep")
        fim = texto.index("\nfi\n", texto.index("o endereço com cadeado será o do nome novo", ini)) + 4
        return subprocess.run(["bash", "-c", f"set -e; ETC={etc} DADOS={dados} ENVF={etc}/legis.env NOME={nome}\n{texto[ini:fim]}"],
                              capture_output=True, text=True)

    def test_ida_e_volta(self):
        with tempfile.TemporaryDirectory() as etc, tempfile.TemporaryDirectory() as dados:
            e = Path(etc)
            (e / "legis.env").write_text("LEGIS_NOME=arame\nTLS_PUBLICO_NOME=arame.local.x\n"
                                         "LEGIS_YOUTUBE_LINK=https://www.youtube.com/@camaraarame/live\n")
            (e / "dominio.token").write_text("token-arame")
            r = self.rodar(etc, dados, "tuntum")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse((e / "dominio.token").exists())
            self.assertEqual((e / "dominio.token.arame").read_text(), "token-arame")
            self.assertIn("LEGIS_NOME=tuntum", (e / "legis.env").read_text())
            self.assertNotIn("TLS_PUBLICO_NOME", (e / "legis.env").read_text())
            self.assertNotIn("LEGIS_YOUTUBE_LINK", (e / "legis.env").read_text())
            (e / "dominio.token").write_text("token-tuntum")
            r = self.rodar(etc, dados, "arame")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual((e / "dominio.token").read_text(), "token-arame")
            self.assertEqual((e / "dominio.token.tuntum").read_text(), "token-tuntum")
            self.assertFalse((e / "dominio.token.arame").exists())

    def test_reinstalar_mantem_o_cadeado_do_mesmo_nome(self):
        with tempfile.TemporaryDirectory() as etc, tempfile.TemporaryDirectory() as dados:
            e, d = Path(etc), Path(dados)
            (d / "tls").mkdir()
            (d / "tls/publico.crt").write_text("crt"); (d / "tls/publico.key").write_text("key")
            (e / "legis.env").write_text("LEGIS_NOME=arame\nTLS_PUBLICO_NOME=arame.local.aggillintelligence.com.br\n"
                                         f"TLS_PUBLICO_CERT={dados}/tls/publico.crt\n")
            self.assertEqual(self.rodar(etc, dados, "arame").returncode, 0)
            self.assertIn("TLS_PUBLICO_NOME=arame.local.aggillintelligence.com.br", (e / "legis.env").read_text())
            self.assertTrue((d / "tls/publico.crt").exists())
            # nome trocado, mas o cadeado já é do nome novo (ex.: LEGIS_NOME velho ficou para trás): fica
            (e / "legis.env").write_text("LEGIS_NOME=barra-do-corda\nTLS_PUBLICO_NOME=arame.local.aggillintelligence.com.br\n")
            self.assertEqual(self.rodar(etc, dados, "arame").returncode, 0)
            self.assertIn("TLS_PUBLICO_NOME=arame.local", (e / "legis.env").read_text())
            self.assertTrue((d / "tls/publico.crt").exists())

    def test_mesmo_nome_nao_mexe(self):
        with tempfile.TemporaryDirectory() as etc, tempfile.TemporaryDirectory() as dados:
            e = Path(etc)
            (e / "legis.env").write_text("LEGIS_NOME=arame\n")
            (e / "dominio.token").write_text("token-arame")
            self.assertEqual(self.rodar(etc, dados, "arame").returncode, 0)
            self.assertEqual((e / "dominio.token").read_text(), "token-arame")


if __name__ == "__main__":
    unittest.main()
