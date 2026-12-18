"""Assinatura Ed25519 dos pacotes (packaging/assinatura.sh) e conferência no instalador."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TEM_OPENSSL = bool(shutil.which("openssl")) and b"OpenSSL 3" in subprocess.run(
    ["openssl", "version"], capture_output=True).stdout if shutil.which("openssl") else False


def bash(script: str, **env) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, cwd=RAIZ,
                          env={**os.environ, **env})


@unittest.skipUnless(TEM_OPENSSL, "OpenSSL 3 ausente")
class Assinatura(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.TemporaryDirectory()
        d = Path(cls.d.name)
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", d / "priv.pem"], check=True)
        pub = subprocess.run(["openssl", "pkey", "-in", d / "priv.pem", "-pubout"], capture_output=True, text=True).stdout
        cls.chave = "".join(pub.strip().splitlines()[1:-1])
        cls.priv = (d / "priv.pem").read_text()
        (d / "pacote.deb.sha256").write_text("abc  pacote.deb\n")

    @classmethod
    def tearDownClass(cls):
        cls.d.cleanup()

    def test_assina_e_confere(self):
        arq = f"{self.d.name}/pacote.deb.sha256"
        r = bash(f'. packaging/assinatura.sh; assinar "{arq}" && conferir "{arq}" "{self.chave}"',
                 LEGIS_CHAVE_ASSINATURA=self.priv)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        # .sha256 trocado: a assinatura não confere
        adulterado = f"{self.d.name}/adulterado.sha256"
        Path(adulterado).write_text("def  pacote.deb\n")
        r = bash(f'. packaging/assinatura.sh; conferir "{adulterado}" "{self.chave}" "{arq}.sig"')
        self.assertNotEqual(r.returncode, 0)

    def test_sem_chave_nao_assina(self):
        arq = f"{self.d.name}/outro.sha256"
        Path(arq).write_text("x\n")
        r = bash(f'. packaging/assinatura.sh; assinar "{arq}"', LEGIS_CHAVE_ASSINATURA="")
        self.assertEqual(r.returncode, 0)
        self.assertFalse(Path(arq + ".sig").exists())

    def test_instalador_leva_a_chave_e_confere(self):
        pub = RAIZ / "packaging" / "chave-assinatura.pub"
        tinha = pub.read_text() if pub.exists() else None
        try:
            pub.write_text(self.chave + "\n")
            destino = f"{self.d.name}/instalar-legis.sh"
            r = bash(f'. packaging/assinatura.sh; instalador_com_chave "{destino}"')
            self.assertEqual(r.returncode, 0, r.stderr)
            texto = Path(destino).read_text()
            self.assertIn(f'CHAVE_ASSINATURA="{self.chave}"', texto)
            # a função do instalador (sem rodar a instalação) aceita a assinatura certa e recusa a errada
            funcao = re.search(r"conferir_assinatura\(\) \{.*?\n\}", texto, re.S).group(0)
            arq = f"{self.d.name}/pacote.deb.sha256"
            bash(f'. packaging/assinatura.sh; assinar "{arq}"', LEGIS_CHAVE_ASSINATURA=self.priv)
            ok = bash(f'CHAVE_ASSINATURA="{self.chave}"\n{funcao}\nconferir_assinatura "{arq}" "{arq}.sig"')
            self.assertEqual(ok.returncode, 0, ok.stderr)
            Path(f"{self.d.name}/ruim.sha256").write_text("trocado\n")
            ruim = bash(f'CHAVE_ASSINATURA="{self.chave}"\n{funcao}\nconferir_assinatura "{self.d.name}/ruim.sha256" "{arq}.sig"')
            self.assertNotEqual(ruim.returncode, 0)
        finally:
            if tinha is None:
                pub.unlink(missing_ok=True)
            else:
                pub.write_text(tinha)

    def test_sem_chave_publica_instalador_fica_como_antes(self):
        destino = f"{self.d.name}/sem-chave.sh"
        if (RAIZ / "packaging" / "chave-assinatura.pub").exists():
            self.skipTest("repositório já tem chave pública")
        r = bash(f'. packaging/assinatura.sh; instalador_com_chave "{destino}"')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('CHAVE_ASSINATURA=""', Path(destino).read_text())


if __name__ == "__main__":
    unittest.main()
