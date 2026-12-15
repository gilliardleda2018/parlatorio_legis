"""Endereço público da Câmara (<nome>.local.aggillintelligence.com.br): o certificado Let's Encrypt vale só para esse
nome (SNI); pelo IP continua o da autoridade da Câmara. Renovado em disco, entra sem reiniciar."""
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from apoio import Servidor, porta_livre

NOME = "arame.local.aggillintelligence.com.br"


def gerar(pasta: Path, cn: str):
    pasta.mkdir(parents=True, exist_ok=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={cn}",
                    "-addext", f"subjectAltName=DNS:{NOME}", "-keyout", str(pasta / "publico.key"),
                    "-out", str(pasta / "publico.crt")], check=True, capture_output=True)


def cn_servido(porta: int, sni: str | None) -> str:
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection(("127.0.0.1", porta), timeout=10) as s:
        with ctx.wrap_socket(s, server_hostname=sni) as t:
            der = t.getpeercert(binary_form=True)
    pem = ssl.DER_cert_to_PEM_cert(der)
    return subprocess.run(["openssl", "x509", "-noout", "-subject"], input=pem, capture_output=True, text=True).stdout


@unittest.skipUnless(shutil.which("openssl"), "openssl ausente")
class Sni(unittest.TestCase):
    def test_nome_publico_tem_o_seu_certificado_e_recarrega(self):
        with tempfile.TemporaryDirectory() as d:
            pub = Path(d) / "pub"
            gerar(pub, "primeiro")
            https = porta_livre()
            srv = Servidor(HTTPS="auto", PORTA_HTTPS=str(https), TLS_PUBLICO_NOME=NOME,
                           TLS_PUBLICO_CERT=str(pub / "publico.crt"), TLS_PUBLICO_KEY=str(pub / "publico.key"),
                           LEGIS_VIGIA_CERTIFICADO="1")
            try:
                self.assertIn("primeiro", cn_servido(https, NOME))
                self.assertIn("primeiro", cn_servido(https, NOME.upper()))
                self.assertNotIn("primeiro", cn_servido(https, None))            # pelo IP: autoridade da Câmara
                self.assertNotIn("primeiro", cn_servido(https, "arame.local"))
                time.sleep(1.1)
                gerar(pub, "renovado")                                          # o certbot renovou
                limite = time.time() + 20
                while "renovado" not in cn_servido(https, NOME) and time.time() < limite:
                    time.sleep(0.5)
                self.assertIn("renovado", cn_servido(https, NOME))
            finally:
                srv.parar()

    def test_sem_arquivo_segue_com_a_autoridade(self):
        https = porta_livre()
        srv = Servidor(HTTPS="auto", PORTA_HTTPS=str(https), TLS_PUBLICO_NOME=NOME,
                       TLS_PUBLICO_CERT="/nao/existe.crt", TLS_PUBLICO_KEY="/nao/existe.key")
        try:
            self.assertIn("CN", cn_servido(https, NOME))
        finally:
            srv.parar()


class PeloIp(unittest.TestCase):
    """Quem abre pelo IP (Não seguro) é levado ao nome público, se o aparelho o alcança."""

    def pagina(self, srv, host):
        import urllib.request
        req = urllib.request.Request(srv.base + "/", headers={"Host": host})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode()

    def test_injeta_so_fora_do_nome_e_com_certificado(self):
        with tempfile.TemporaryDirectory() as d:
            crt = Path(d) / "publico.crt"
            crt.write_text("x")
            srv = Servidor(TLS_PUBLICO_NOME=NOME, TLS_PUBLICO_CERT=str(crt), PORTA_HTTPS="443")
            try:
                pelo_ip = self.pagina(srv, "192.168.0.6")
                self.assertIn(f'var d="https://{NOME}"', pelo_ip)
                self.assertIn("location.replace", pelo_ip)
                self.assertLess(pelo_ip.index("location.replace"), pelo_ip.lower().index("</head>"))
                self.assertIn(f"https://{NOME}", self.pagina(srv, "arame.local:443"))
                self.assertNotIn("location.replace", self.pagina(srv, NOME))
                self.assertNotIn("location.replace", self.pagina(srv, NOME.upper() + ":443"))
            finally:
                srv.parar()
            crt.unlink()                                                       # sem certificado ainda: nada muda
            srv = Servidor(TLS_PUBLICO_NOME=NOME, TLS_PUBLICO_CERT=str(crt))
            try:
                self.assertNotIn("location.replace", self.pagina(srv, "192.168.0.6"))
            finally:
                srv.parar()

    def test_certificado_com_cadeado_nao_pede_instalar(self):
        import urllib.request
        def cert(srv, host, extra=""):
            req = urllib.request.Request(srv.base + "/certificado" + extra, headers={"Host": host, "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.read().decode()
        with tempfile.TemporaryDirectory() as d:
            crt = Path(d) / "publico.crt"
            crt.write_text("x")
            https = porta_livre()
            srv = Servidor(HTTPS="auto", TLS_PUBLICO_NOME=NOME, TLS_PUBLICO_CERT=str(crt), PORTA_HTTPS=str(https))
            try:
                pagina = cert(srv, "192.168.0.6")
                self.assertIn("Não precisa instalar nada", pagina)
                self.assertIn(f"https://{NOME}:{https}/", pagina)
                self.assertNotIn("Não precisa instalar nada", cert(srv, "192.168.0.6", "?local=1"))   # sem internet
            finally:
                srv.parar()
            crt.unlink()
            srv = Servidor(HTTPS="auto", TLS_PUBLICO_NOME=NOME, TLS_PUBLICO_CERT=str(crt), PORTA_HTTPS=str(porta_livre()))
            try:
                self.assertNotIn("Não precisa instalar nada", cert(srv, "192.168.0.6"))      # certificado ainda não saiu
            finally:
                srv.parar()

    def test_http_pelo_ip_vai_ao_cadeado(self):
        import urllib.error
        import urllib.request

        class SemSeguir(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        abrir = urllib.request.build_opener(SemSeguir).open

        def get(srv, host):
            try:
                with abrir(urllib.request.Request(srv.base + "/presidente?x=1", headers={"Host": host}), timeout=10) as r:
                    return r.status, r.read().decode(), r.headers.get("Location")
            except urllib.error.HTTPError as e:
                return e.code, "", e.headers.get("Location")
        with tempfile.TemporaryDirectory() as d:
            crt = Path(d) / "publico.crt"
            crt.write_text("x")
            https = porta_livre()
            srv = Servidor(HTTPS="auto", TLS_PUBLICO_NOME=NOME, TLS_PUBLICO_CERT=str(crt), PORTA_HTTPS=str(https))
            try:
                st, corpo, _ = get(srv, "192.168.0.12")
                self.assertEqual(st, 200)
                self.assertIn(f'"https://{NOME}:{https}/presidente?x=1"', corpo)          # alcança o nome: cadeado
                self.assertIn(f'"https://192.168.0.12:{https}/presidente?x=1"', corpo)    # não alcança: IP como antes
                st, _, onde = get(srv, NOME)                                               # já no nome: 301 normal
                self.assertEqual((st, onde), (301, f"https://{NOME}:{https}/presidente?x=1"))
            finally:
                srv.parar()
            crt.unlink()                                                                   # sem certificado: 301 ao IP
            srv = Servidor(HTTPS="auto", TLS_PUBLICO_NOME=NOME, TLS_PUBLICO_CERT=str(crt), PORTA_HTTPS=str(https))
            try:
                st, _, onde = get(srv, "192.168.0.12")
                self.assertEqual((st, onde), (301, f"https://192.168.0.12:{https}/presidente?x=1"))
            finally:
                srv.parar()

    def test_porta_https_diferente_vai_no_destino(self):
        with tempfile.TemporaryDirectory() as d:
            crt = Path(d) / "publico.crt"
            crt.write_text("x")
            srv = Servidor(TLS_PUBLICO_NOME=NOME, TLS_PUBLICO_CERT=str(crt), PORTA_HTTPS="8443")
            try:
                self.assertIn(f'var d="https://{NOME}:8443"', self.pagina(srv, "192.168.0.6:8443"))
            finally:
                srv.parar()


class Comando(unittest.TestCase):
    def test_hook_so_aceita_o_proprio_dominio(self):
        legis = Path(__file__).resolve().parent.parent / "packaging/deb/raiz/usr/sbin/legis"
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "CERTBOT_DOMAIN": "outra.local.aggillintelligence.com.br", "CERTBOT_VALIDATION": "x" * 43}
            # roda as funções sem ser root: só a checagem do domínio (nome vem do legis.env, aqui ausente → hostname)
            r = subprocess.run(["bash", "-c", f'source <(sed "/^case /,\\$d" "{legis}"); ENVF={d}/nada; acme_hook auth'],
                               env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("domínio inesperado", r.stdout + r.stderr)

    def rodar_dominio_ip(self, d, respostas_ip):
        """controle falso: /ip responde na ordem de respostas_ip (código, corpo); /registrar devolve um token novo."""
        legis = Path(__file__).resolve().parent.parent / "packaging/deb/raiz/usr/sbin/legis"
        Path(f"{d}/legis.env").write_text("LEGIS_NOME=tuntum\nPORTA_HTTPS=8444\n")
        Path(f"{d}/dominio.token").write_text("token-antigo\n")
        Path(f"{d}/.pins-enviados").write_text("x")
        falso = f'''
controle() {{
  echo "$1 $2" >> {d}/chamadas
  case "$1" in
    registrar) printf '{{"token":"token-novo"}}' ;;
    ip) echo >> {d}/n; r=$(sed -n "$(wc -l < {d}/n)p" {d}/respostas); [ "${{r%% *}}" = 200 ] && return 0
        echo "Controle respondeu ${{r%% *}}: ${{r#* }}" >&2; return 1 ;;
  esac
}}
ip_da_maquina() {{ printf 192.168.0.6; }}'''
        Path(f"{d}/respostas").write_text("".join(f"{c} {b}\n" for c, b in respostas_ip))
        return subprocess.run(["bash", "-c", f'source <(sed "/^case /,\\$d" "{legis}"); ENVF={d}/legis.env; '
                               f'DADOS={d}; TOKEN_DOMINIO={d}/dominio.token; {falso}\ndominio_ip_assumindo'],
                              capture_output=True, text=True)

    def test_nome_assumido_por_outra_maquina_registra_de_novo(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.rodar_dominio_ip(d, [(400, '{"detail":"Nome ou token não conferem."}'), (200, "{}")])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("estava com outra máquina", r.stdout)
            self.assertEqual(Path(f"{d}/dominio.token").read_text().strip(), "token-novo")
            self.assertEqual(Path(f"{d}/.dominio-ip").read_text(), "192.168.0.6")
            self.assertFalse(Path(f"{d}/.pins-enviados").exists())   # PINs vão de novo para o Controle
            chamadas = Path(f"{d}/chamadas").read_text().splitlines()
            self.assertEqual([c.split()[0] for c in chamadas], ["ip", "registrar", "ip"])
            self.assertIn("token-novo", chamadas[2])
            self.assertIn('"porta_https": "8444"', chamadas[0])
            self.assertEqual(Path(f"{d}/.dominio-porta-https").read_text(), "8444")

    def test_outro_erro_nao_troca_o_token(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.rodar_dominio_ip(d, [(503, '{"detail":"Serviço de endereços indisponível"}')])
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("indisponível", r.stderr)
            self.assertEqual(Path(f"{d}/dominio.token").read_text().strip(), "token-antigo")
            self.assertEqual(Path(f"{d}/chamadas").read_text().split()[0], "ip")


class Pins(unittest.TestCase):
    """PINs ainda iniciais (os que o Controle mostra ao admin no guia): quem trocou some da lista."""

    def rodar(self, d, estado, pin_env):
        import json, sqlite3
        db = sqlite3.connect(f"{d}/legis.db")
        db.execute("create table estado (id integer primary key, json text)")
        db.execute("insert into estado values (1, ?)", (json.dumps(estado),))
        db.commit(); db.close()
        Path(f"{d}/legis.env").write_text(f"PIN_PRESIDENTE={pin_env}\n")
        legis = Path(__file__).resolve().parent.parent / "packaging/deb/raiz/usr/sbin/legis"
        r = subprocess.run(["bash", "-c", f'source <(sed "/^case /,\\$d" "{legis}"); DADOS={d}; ENVF={d}/legis.env; pins_iniciais'],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_so_os_que_ainda_nao_trocaram(self):
        estado = {"parls": [{"id": "a", "nome": "Ana"}, {"id": "b", "nome": "Bruno"}],
                  "_pinsIniciais": {"b": "4821"}, "_pinPresidente": ""}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.rodar(d, estado, "21629367"),
                             {"presidente": "21629367", "vereadores": [{"nome": "Bruno", "pin": "4821"}]})
        estado["_pinPresidente"] = "hash-do-novo"                                 # presidente trocou
        estado["_pinsIniciais"] = {}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.rodar(d, estado, "21629367"), {"presidente": "", "vereadores": []})


if __name__ == "__main__":
    unittest.main()
