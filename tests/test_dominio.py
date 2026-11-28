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


if __name__ == "__main__":
    unittest.main()
