"""Instalador e instalação extra, nos trechos que decidem por conta própria: servidor Debian/Ubuntu sem tela não é
"computador de trabalho"; a videoconferência tenta subir de novo antes de desistir; o que não terminou fica
anotado e a instalação extra tenta de novo sozinha (até 3 vezes). Os trechos são os reais dos scripts, rodados com
comandos simulados (sem root, sem Docker)."""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def trecho(arquivo, inicio, fim):
    texto = (RAIZ / arquivo).read_text()
    i = texto.index(inicio)
    return texto[i:texto.index(fim, i)]


def falso(pasta: Path, nome: str, corpo: str):
    arq = pasta / nome
    arq.write_text("#!/bin/bash\n" + corpo + "\n")
    arq.chmod(arq.stat().st_mode | stat.S_IEXEC)
    return arq


class ComputadorDeTrabalho(unittest.TestCase):
    """area_de_trabalho(): o alvo graphical.target sozinho (padrão do Debian em servidor) não conta."""

    def rodar(self, dm_ligado=False, arq_dm=None, sessao=None):
        with tempfile.TemporaryDirectory() as d:
            bin_ = Path(d) / "bin"
            bin_.mkdir()
            falso(bin_, "systemctl", f"""case "$1" in
  get-default) echo graphical.target ;;
  is-enabled) exit {0 if dm_ligado else 1} ;;
esac""")
            falso(bin_, "loginctl", f"""case "$1" in
  list-sessions) {'echo "3 1000 ana seat0 tty2"' if sessao else 'true'} ;;
  show-session) echo {sessao or 'tty'} ;;
esac""")
            funcao = trecho("packaging/instalar-legis.sh", "area_de_trabalho() {", "\n}\n") + "\n}\n"
            env = {"PATH": f"{bin_}:/usr/bin:/bin", "LEGIS_ARQ_DM": arq_dm or str(Path(d) / "nao-existe")}
            r = subprocess.run(["bash", "-c", funcao + "area_de_trabalho"], env=env, capture_output=True, text=True)
            return r.returncode == 0

    def test_servidor_debian_sem_tela_nao_e_computador_de_trabalho(self):
        self.assertFalse(self.rodar())

    def test_gerenciador_de_login_grafico_ligado(self):
        self.assertTrue(self.rodar(dm_ligado=True))

    def test_gerenciador_de_login_em_default_display_manager(self):
        with tempfile.TemporaryDirectory() as d:
            gdm = falso(Path(d), "gdm3", "true")
            arq = Path(d) / "default-display-manager"
            arq.write_text(f"{gdm}\n")
            self.assertTrue(self.rodar(arq_dm=str(arq)))
            arq.write_text("/usr/sbin/nao-instalado\n")  # sobra de desinstalação: não conta
            self.assertFalse(self.rodar(arq_dm=str(arq)))

    def test_sessao_grafica_aberta(self):
        self.assertTrue(self.rodar(sessao="wayland"))
        self.assertFalse(self.rodar(sessao="tty"))


class VideoconferenciaTentaDeNovo(unittest.TestCase):
    """instalar-jitsi.sh: compose up que estoura o tempo tenta de novo; depois de 3, desiste com aviso e erro."""

    def rodar(self, falhas):
        with tempfile.TemporaryDirectory() as d:
            cont = Path(d) / "tentativas"
            cont.write_text("0")
            compose = falso(Path(d), "compose", f"""n=$(( $(cat {cont}) + 1 )); echo $n > {cont}
echo "timeout=$COMPOSE_HTTP_TIMEOUT"
[ $n -gt {falhas} ]""")
            bloco = trecho("deploy/jitsi/instalar-jitsi.sh", "export COMPOSE_HTTP_TIMEOUT", 'if [ "${SEM_PARLATORIO')
            script = f'set -euo pipefail\nCOMPOSE=("{compose}")\n{bloco}\necho SUBIU'
            r = subprocess.run(["bash", "-c", script], env={"PATH": "/usr/bin:/bin", "JITSI_ESPERA": "0"},
                               capture_output=True, text=True)
            return r.returncode, r.stdout, int(cont.read_text())

    def test_sobe_na_terceira(self):
        codigo, saida, tentativas = self.rodar(falhas=2)
        self.assertEqual((codigo, tentativas), (0, 3))
        self.assertIn("SUBIU", saida)
        self.assertIn("timeout=300", saida)  # espera mais que os 60 s do compose
        self.assertIn("tentativa 1 de 3", saida)

    def test_desiste_depois_de_3_com_aviso(self):
        codigo, saida, tentativas = self.rodar(falhas=5)
        self.assertEqual((codigo, tentativas), (1, 3))
        self.assertNotIn("SUBIU", saida)
        self.assertIn("sudo legis extras", saida)


class PendenciasDaInstalacaoExtra(unittest.TestCase):
    """legis extras: o que não terminou fica em .extras-pendentes, aparece no estado e ganha nova tentativa
    automática (até 3); quando tudo termina, as anotações somem."""

    def rodar(self, dados: Path, falhas: str):
        bin_ = dados / "bin"
        bin_.mkdir(exist_ok=True)
        falso(bin_, "systemd-run", f'echo "$@" >> {dados}/agendado')
        bloco = trecho("packaging/deb/raiz/usr/sbin/legis", '  if [ -n "$falhas" ]; then', '  echo "== concluído =="')
        script = f'DADOS="{dados}"; falhas="{falhas}"\nf() {{\n{bloco}\n}}\nf'
        env = {"PATH": f"{bin_}:/usr/bin:/bin"}
        r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    @unittest.skipUnless(os.path.isdir("/run/systemd/system"), "precisa de systemd para agendar")
    def test_anota_reagenda_e_para_em_3(self):
        with tempfile.TemporaryDirectory() as d:
            dados = Path(d)
            saida = self.rodar(dados, " videoconferência")
            self.assertIn("Nova tentativa sozinha em 10 minutos", saida)
            self.assertEqual((dados / ".extras-pendentes").read_text().strip(), "videoconferência")
            self.assertIn("--on-active=10min", (dados / "agendado").read_text())
            self.rodar(dados, " videoconferência")
            saida = self.rodar(dados, " videoconferência")  # terceira: não agenda mais
            self.assertIn("Rode  sudo legis extras", saida)
            self.assertEqual(len((dados / "agendado").read_text().splitlines()), 2)
            self.rodar(dados, "")  # terminou: limpa
            self.assertFalse((dados / ".extras-pendentes").exists())
            self.assertFalse((dados / ".extras-tentativas").exists())

    def test_estado_mostra_o_pendente(self):
        texto = (RAIZ / "packaging/deb/raiz/usr/sbin/legis").read_text()
        self.assertIn('.extras-pendentes" ] && printf " Pendente:', texto)


if __name__ == "__main__":
    unittest.main()
