#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Escolhe as portas TCP da primeira instalação nativa do LEGIS."""
import errno
from itertools import chain
import socket
import sys


def selecionar_porta(preferida, inicio_alternativas, excluidas=()):
    for porta in chain((preferida,), range(inicio_alternativas, 65536)):
        if porta in excluidas:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as servidor:
            servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                servidor.bind(("0.0.0.0", porta))
                servidor.listen(1)
            except OSError as erro:
                if erro.errno not in (errno.EADDRINUSE, errno.EACCES, errno.EPERM):
                    raise
            else:
                return porta
    raise RuntimeError(f"Nenhuma porta TCP livre para substituir a porta {preferida}.")


if __name__ == "__main__":
    try:
        http = selecionar_porta(80, 8090)
        https = selecionar_porta(443, 8443, {http})
    except (OSError, RuntimeError) as erro:
        sys.exit(f"LEGIS: {erro}")
    print(http, https)
