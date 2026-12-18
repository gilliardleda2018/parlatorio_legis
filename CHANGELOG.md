# Mudanças

## Não publicado

### Correções da auditoria (dez/2026)

- Suspensão por inadimplência não interrompe mais a sessão em curso: novos logins param na hora, mas quem já está
  dentro segue até a sessão ser encerrada (no máximo 12 h), com aviso. Sem sessão em curso, vale na hora, como antes.
  O Controle vê `aguarda_fim_da_sessao` na organização.
- Licença AGPL-3.0 (`LICENSE`), com link do código-fonte no rodapé das páginas públicas e no `copyright` do `.deb`.
- Painel dos pacotes não cai mais em máquinas sem o comando `ip` (macOS, contêiner mínimo).
- `.deb`: liquidsoap, python3-tk e pkexec passam a recomendados; o instalador põe a rádio quando ela está ligada e o
  configurador gráfico só onde há área de trabalho.
- Tuntum é o modelo das outras Câmaras e não está congelada: o comentário do modelo e o fluxo "Versão" diziam o contrário.
- README: Python 3.11 ou mais novo; regra do `PIN_PRESIDENTE` (forte pode seguir valendo; curto, óbvio ou sorteado
  obriga a troca).

### Acessos geridos pelo Controle Aggilli (aggilli-ecossistema-v1)

- Novas rotas assinadas `/v1/ecossistema/...` (`server/ecossistema.py`): o Controle lista a Presidência e os
  parlamentares, cadastra parlamentar (PIN de 8 dígitos devolvido uma vez, troca obrigatória), muda `parlamentar` ↔
  `lider`, bloqueia/libera (bloquear derruba as sessões), dá PIN novo e exclui. A Presidência é o único administrador:
  não pode ser bloqueada, rebaixada nem excluída.
- Suspensão da Câmara por inadimplência: ninguém entra (Presidência inclusive) e as sessões abertas param, com o aviso
  "Acesso suspenso por pendência financeira; fale com a Aggilli."; nada é apagado e reativar devolve o acesso anterior.
- Conferência Ed25519 em Python puro (`server/ed25519.py`), sem dependências novas. Janela de 2 minutos, nonce único,
  corpo até 16 KiB. Toda ação entra na auditoria encadeada como `controle:<ator>`, nunca com o PIN.
- Desligado sem `CONTROLE_ECOSSISTEMA_CHAVE` (404 em tudo). `LEGIS_ECOSSISTEMA_ID` dá um id próprio a cada Câmara
  quando o Controle gerir várias.
- `/api/pins-iniciais` deixa de listar PINs que não ficam guardados (os dados pelo Controle).
- Servidor aceita `PATCH` e `DELETE` (só nessas rotas); com HTTPS ativo, pedidos que não são GET seguem com 308.
- Documentação: `docs/ECOSSISTEMA-USUARIOS.md`.
