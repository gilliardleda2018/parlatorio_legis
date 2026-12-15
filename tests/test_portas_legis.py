import runpy
import socket
import unittest
from pathlib import Path


selecionar_porta = runpy.run_path(Path(__file__).resolve().parents[1] / "scripts" / "portas_legis.py")["selecionar_porta"]


class PortasLegis(unittest.TestCase):
    def test_prefere_porta_livre(self):
        with socket.socket() as s:
            s.bind(("0.0.0.0", 0))
            porta = s.getsockname()[1]
        self.assertEqual(selecionar_porta(porta, 8090), porta)

    def test_pula_porta_ocupada_e_porta_reservada(self):
        with socket.socket() as preferida, socket.socket() as alternativa:
            preferida.bind(("127.0.0.1", 0))
            preferida.listen()
            alternativa.bind(("0.0.0.0", 0))
            alternativa.listen()
            ocupada = alternativa.getsockname()[1]
            escolhida = selecionar_porta(preferida.getsockname()[1], ocupada, {ocupada + 1})
            self.assertGreaterEqual(escolhida, ocupada + 2)

    def test_falha_quando_nao_resta_alternativa(self):
        with self.assertRaisesRegex(RuntimeError, "Nenhuma porta TCP livre"):
            selecionar_porta(65535, 65535, {65535})
