# Apollo Sim — Apollo 11

Opere o painel DSKY e acompanhe a descida do módulo lunar Eagle em uma simulação 2D para Windows. O painel conversa por TCP com o **yaAGC** executando o **Luminary 099**, software de voo do módulo lunar da Apollo 11. O modelo de voo em Python simula a etapa vertical final a partir de 180 metros.

**[Manual de operação em PDF](docs/manual-de-operacao.pdf)** · Instalação, painel DSKY, exercício de pouso manual e diagnóstico de problemas.

![Painel DSKY e instrumentos da descida do Eagle](painel.png)

## Instalação

Ambiente testado: Windows x64, Python 3.12, Pygame 2.6.1 e [MSYS2 UCRT64](https://www.msys2.org/). Instale o [Python 3.12](https://www.python.org/downloads/windows/) e o MSYS2 antes de começar.

**1. No terminal MSYS2 UCRT64**, instale as ferramentas, clone o projeto e compile as dependências:

```bash
pacman -S --needed git gawk mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-libsystre
cd "$(cygpath -u "$USERPROFILE")/Downloads"
git clone https://github.com/krisdanner/apollo-sim.git
cd apollo-sim
bash build.sh
```

O script baixa a revisão [`dc35db4` do Virtual AGC](https://github.com/virtualagc/virtualagc/tree/dc35db46d8a36929679067a36a90b3b125bf47c3) em `.virtualagc/` e gera apenas `yaYUL/yaYUL.exe`, `yaAGC/yaAGC.exe`, `Luminary099/Luminary099.bin` e a tabela de símbolos. A compilação dispensa GTK e wxWidgets.

O montador pode avisar `May overflow memory bank` em `ERASABLE_ASSIGNMENTS.agc:1001`. A ROM validada tem 73.728 bytes e SHA-256 `1f5326e038de5b741b2f27b01ec949dbd688cf1906994e997402587c8628f40e`.

**2. No PowerShell**, instale o Pygame e execute:

```powershell
cd "$HOME\Downloads\apollo-sim"
python3.12 -m pip install -r requirements.txt
python3.12 .\apollo_sim.py
```

Se sua instalação usa o inicializador `py`, substitua `python3.12` por `py -3.12`. O simulador abre e fecha seu próprio processo yaAGC. A porta TCP `19697` precisa estar livre.

## Primeiro voo

1. Aguarde o DSKY iniciar. Os visores podem começar apagados. Clique em **VERB → 3 → 5 → ENTR** para testar as luzes e os dígitos.
2. Selecione **LOCAL** e pressione **Espaço**. Acompanhe a velocidade vertical e o combustível até o contato com o solo.
3. Pressione **F2** para recomeçar. Experimente **MANUAL** e ajuste o empuxo com **↑** e **↓**. O simulador considera suave um pouso a até 2 m/s.

| Modo | Quem controla o motor |
| --- | --- |
| LOCAL | Controlador de velocidade em Python. É o modo inicial. |
| MANUAL | Piloto, pelas setas do teclado. |
| AGC | Luminary, pelos sinais de ignição, corte e variação do empuxo. |

O DSKY aceita cliques e atalhos: `V` VERB, `N` NOUN, `C` CLR, `P` PRO, `K` KEY REL, `R` RSET, `Enter` ENTR, números e sinais. Mantenha `P` pressionado para segurar PRO. **Esc** encerra a aplicação.

## Integração e limites

O modo AGC começa com o computador recém-inicializado. **Sem uma sequência de ignição, o Eagle cai em queda livre.** A simulação não fornece o estado orbital, os dados de missão nem o radar de pouso necessários para reproduzir a descida histórica autônoma. A trajetória é vertical, com o eixo X alinhado para cima e gravidade de 1,62 m/s².

Os pacotes de quatro bytes seguem `FormIoPacket` em [`agc_utilities.c`](https://github.com/virtualagc/virtualagc/blob/dc35db46d8a36929679067a36a90b3b125bf47c3/yaAGC/agc_utilities.c): `00uccccc 01cccvvv 10vvvvvv 11vvvvvv`. `u` marca uma máscara, `c` codifica o canal e `v` o valor de 15 bits. Os canais abaixo estão em octal.

- `010`, `011` e `0163`: dígitos, sinais e luzes do DSKY; `015` e `032`: teclado e PRO.
- `0237`: incrementos de PIPAX, um pulso por centímetro por segundo de velocidade adquirido pelo empuxo.
- `011`: comandos de ligar e desligar o motor. A extensão local `dps.inc` envia pelo canal `0164` os pulsos do registro `THRUST` (`055`) quando o bit 4 de `014` aciona o controle. O simulador ativa essa extensão com `APOLLO_SIM_DPS=1`.

## Créditos e licença

O código original do Apollo Sim está sob a [licença MIT](LICENSE). O [Virtual AGC](https://github.com/virtualagc/virtualagc) é baixado separadamente e mantém [suas próprias licenças](https://github.com/virtualagc/virtualagc/blob/dc35db46d8a36929679067a36a90b3b125bf47c3/LICENSE.txt). O yaAGC modificado continua sujeito à GPL v2 ou posterior. Os executáveis e a ROM não são distribuídos neste repositório.
