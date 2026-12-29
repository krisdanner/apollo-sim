# Apollo Sim — Apollo 11

Opere o DSKY e pilote o Eagle em uma simulação 2D para Windows. No treino **P66**, as rotinas do **Luminary 099** executadas pelo **yaAGC** calculam a variação do empuxo. O simulador fornece os sensores, a dinâmica do veículo e as condições iniciais.

**[Manual de operação em PDF](docs/manual-de-operacao.pdf)** · Instalação, DSKY, pilotagem, treino P66 (p. 5), AGC direto (p. 6) e diagnóstico (p. 7).

**Para pousar com o Luminary**, use o cenário **P66** que aparece ao abrir o simulador. Clique em **V16 N60** para monitorar a descida e pressione **Espaço**. Se você selecionou **P00 → AGC** e o Eagle está em queda livre, [veja por que o motor permanece desligado](#queda-livre-no-agc-direto).

![Painel DSKY e instrumentos da descida do Eagle](painel.png)

## Instalação

**Atualização de uma cópia clonada:** feche o simulador, abra o MSYS2 UCRT64 na pasta `apollo-sim` e execute `git pull --ff-only`. Após a atualização, execute `bash build.sh` para recompilar o yaAGC com o suporte a P66 e à seleção pelo DSKY.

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

## Selecionar um cenário pelo DSKY

Em **TREINO**, clique em `VERB 3 7 ENTR 6 6 ENTR` ou digite `V 3 7 Enter 6 6 Enter`. Substitua `66` por `00`, `63`, `64` ou `67` para escolher outra fase. O último `ENTR` **reinicia o voo e o emulador**, assim como clicar no cenário no topo. Aguarde `PRONTO` e pressione **Espaço**. Para trocar entre controle manual e automático sem perder altitude e velocidade, use `THROTTLE` no painel direito.

**F3** alterna a interpretação de `V37` entre **TREINO** e **ROM** até reiniciar o cenário. Em ROM, a seleção segue as regras do Luminary sem carregar cenários. P00 e P63 admitem seleção direta; P64, P66 e P67 dependem de transições de voo e podem gerar `OPR ERR` se solicitados diretamente. Para explorar programas nativos, use o cenário P00 e pressione F3. Os demais números ficam a cargo do Luminary em ambos os modos.

## Pouso com o Luminary

1. O simulador abre em **P66**. Cada botão de cenário no topo reinicia o emulador. O Eagle começa a 60 m, a −1,50 m/s, com o motor já regulado para o peso inicial.
2. Clique em **V16 N60** e aguarde o DSKY. O atalho envia as sete teclas reais. R1 e R2 mostram as velocidades horizontal e vertical em décimos de pé/s, R3 a altitude em pés. Na partida, `−00049` significa −4,9 pés/s e `+00197` corresponde a 60 m.
3. Pressione **Espaço**. Cada toque em **↑** soma 1 pé/s à velocidade vertical desejada, freando a descida. **↓** subtrai 1 pé/s e acelera a descida. Observe a meta, o valor confirmado pelo Luminary e o contador `RODCOMP`. A resposta é calculada uma vez por segundo. Uma meta positiva comanda subida.
4. Em **HOLD**, use **← →** para inclinar até 25°. Soltar a tecla mantém a inclinação. Clique em **MODE → AUTO** para frear o deslocamento lateral. Para pousar suavemente, mantenha até 2 m/s na vertical, 1 m/s na horizontal e 10° de inclinação.

| Cenário | Condições e controle |
| --- | --- |
| P00 | Painel clássico, 180 m, modos LOCAL, MANUAL ou AGC direto. |
| P63 | Frenagem local a partir de 1.350 m. Passa a P64 aos 280 m. |
| P64 | Aproximação local. Passa ao treino P66 aos 60 m. |
| P66 | Controle da velocidade vertical pelo Luminary. **THROTTLE → AUTO** volta a esse controle após pilotagem manual. |
| P67 | Potência manual a partir de 35 m. Segure **↑ ↓** para variar o empuxo. |

### Lunar Module Control

O painel à direita da animação fica ativo nos cenários de treino. A seleção atual aparece em dourado. Em P00, os controles clássicos ficam abaixo da animação.

| Controle | Operação |
| --- | --- |
| GUIDANCE | **PGNS** habilita o controle pelo Luminary. **AGS** seleciona uma reserva manual simplificada. |
| MODE | **AUTO** freia a deriva lateral. **HOLD** mantém a inclinação escolhida. |
| THROTTLE | **MAN** permite ajustar a potência. Para voltar ao controle de descida, selecione **PGNS** e **AUTO** com o motor ligado. |
| ENGINE | **ARM** permite ligar o motor. **OFF** desarma e corta o motor. |
| LANDING RADAR | **ON** habilita a correção de altitude. **OFF** mantém a navegação inercial. |
| RATE OF DESCENT | Em P66, **+1 FT/S** reduz a descida e **−1 FT/S** acelera a descida. |
| ENGINE START / STOP | **ENGINE STOP** corta o motor e passa para manual. Para religar, selecione **ARM** e pressione **ENGINE START**. |
| ABORT | Durante a descida, aplica empuxo máximo até atingir +3 m/s, se houver combustível e altura suficientes. |

**F2** ou **NOVO VOO** recarrega o cenário escolhido inicialmente.

## Painel clássico (P00)

1. Clique em **P00** e aguarde o DSKY iniciar. Os visores podem começar apagados. Clique em **VERB → 3 → 5 → ENTR** para testar as luzes e os dígitos.
2. Selecione **LOCAL** e pressione **Espaço**. Acompanhe a velocidade vertical e o combustível até o contato com o solo.
3. Pressione **F2** para recomeçar. Experimente **MANUAL** e ajuste o empuxo com **↑** e **↓**. O simulador considera suave um pouso a até 2 m/s.

| Modo | Quem controla o motor |
| --- | --- |
| LOCAL | Controlador de velocidade em Python. É o modo inicial. |
| MANUAL | Piloto, pelas setas do teclado. |
| AGC | Luminary, pelos sinais de ignição, corte e variação do empuxo. |

O DSKY aceita cliques e atalhos: `V` VERB, `N` NOUN, `C` CLR, `P` PRO, `K` KEY REL, `R` RSET, `Enter` ENTR, números e sinais. Mantenha `P` pressionado para segurar PRO. **Esc** encerra a aplicação.

## Queda livre no AGC direto

Em **P00 → AGC**, o Eagle só recebe empuxo quando o computador comanda a ignição. Ao iniciar, o [Luminary 099 manda desligar o motor e zera `THRUST`](https://github.com/virtualagc/virtualagc/blob/dc35db46d8a36929679067a36a90b3b125bf47c3/Luminary099/FRESH_START_AND_RESTART.agc#L74-L78). O cenário P00 começa a 180 m, com velocidade vertical de −6 m/s, sem o estado de missão necessário para uma queima automática. **Espaço** inicia a simulação física. Enquanto aparecerem `AGC MOTOR OFF` e `EMPUXO 0%`, a gravidade lunar aumenta a velocidade de queda em 1,62 m/s a cada segundo.

| Objetivo | Como proceder |
| --- | --- |
| Continuar o voo em P00 | Se ainda houver altitude para frear, clique em **LOCAL**. A troca mantém a posição e a velocidade atuais. |
| Iniciar um treino de pouso com o Luminary | Clique em **P66** no topo ou, em **TREINO**, use `VERB 3 7 ENTR 6 6 ENTR`. Isso reinicia o voo a 60 m com o motor ligado. |
| Observar os comandos originais do computador | Em **P00**, pressione **F3** até aparecer **ROM**. A tecla muda a interpretação de `V37`; a seleção do motor continua nos botões **LOCAL**, **MANUAL** e **AGC**. |

Em **LOCAL** ou **MANUAL**, `AGC MOTOR OFF` informa o estado do comando do computador. Confira **EMPUXO** para saber a potência aplicada à nave. `V16 N60` exibe dados; `V99` é uma solicitação de autorização apresentada pelo Luminary durante uma sequência de ignição. Nenhum dos dois inicia uma queima por conta própria.

## Integração e limites

Os botões Pxx identificam **cenários didáticos**. Quando o computador deixa `PROG` em branco, o indicador dourado `SIM` identifica o número do cenário exibido ali pelo simulador. Uma indicação da ROM tem prioridade. Durante o treino, o simulador envia dados ao espaço de memória dos NOUNs 60, 63, 66 e 67. Evite iniciar outros programas de missão nesse contexto, pois eles podem reutilizar esses endereços.

Em `trainer.inc`, uma instância isolada da CPU usa a mesma ROM para executar `DESCBITS`, `RODCOMP` e o trecho de `THROTTLE` até a escrita do canal 014. O simulador fornece o estado a cada ciclo de um segundo e preserva a meta entre ciclos. Os endereços dependem da ROM verificada por `build.sh`. `FALHA P66` interrompe o exercício se o controle deixar de responder.

As condições de partida e os parâmetros de controle são de treino. P63, P64, o controle de atitude, a reserva e o aborto são aproximações locais. O modelo usa gravidade constante de 1,62 m/s², dois eixos de translação, uma inclinação, PIPAs quantizados e radar idealizado. A missão orbital completa, o AGS e os programas históricos de aborto ficam fora do escopo.

Os pacotes de quatro bytes seguem `FormIoPacket` em [`agc_utilities.c`](https://github.com/virtualagc/virtualagc/blob/dc35db46d8a36929679067a36a90b3b125bf47c3/yaAGC/agc_utilities.c): `00uccccc 01cccvvv 10vvvvvv 11vvvvvv`. `u` marca uma máscara, `c` codifica o canal e `v` o valor de 15 bits. Os canais abaixo estão em octal.

- `010`, `011` e `0163`: dígitos, sinais e luzes do DSKY; `015` e `032`: teclado e PRO.
- `016`: bits 6 e 7 do seletor ROD. `0237` e `0240`: pulsos dos acelerômetros X e Y, com resolução de 1 cm/s.
- `0140` a `0157`: extensão de treino para condições iniciais, sensores, sincronização e resposta do controlador. `0155` comunica o número confirmado em `MMNUMBER` na entrada de `V37`, depois da validação dos dois dígitos pelo PINBALL. O radar atende às seleções de pouso no canal `013` por `RNRAD`.
- `011`: comandos de ligar e desligar o motor. A extensão local `dps.inc` envia pelo canal `0164` os pulsos do registro `THRUST` (`055`) quando o bit 4 de `014` aciona o controle. O simulador ativa essa extensão com `APOLLO_SIM_DPS=1`.

## Verificação

Com o simulador fechado, rode `python3.12 test_flight.py` na pasta do projeto. O teste inicia o yaAGC, verifica `V16N60`, exercita os dois sentidos do comando ROD e simula pousos em tempo acelerado desde P66 e P63.

Em seguida, `python3.12 test_dsky.py` testa a seleção de cenários com eventos de mouse e teclado na interface Pygame conectada ao yaAGC, incluindo entrada incompleta, código sem cenário e modo ROM.

## Créditos e licença

O código original do Apollo Sim está sob a [licença MIT](LICENSE). O [Virtual AGC](https://github.com/virtualagc/virtualagc) é baixado separadamente e mantém [suas próprias licenças](https://github.com/virtualagc/virtualagc/blob/dc35db46d8a36929679067a36a90b3b125bf47c3/LICENSE.txt). O yaAGC modificado continua sujeito à GPL v2 ou posterior. Os executáveis e a ROM não são distribuídos neste repositório.
