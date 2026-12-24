# iFix Go Bancada

Programa da iFix Go para Mac e Windows. Abre o **Analisador de bancada** do Academy
(ifixgo.com.br/academy) numa janela própria e lê o iPhone/iPad ligado no cabo:

- aparelho e iOS (série, IMEIs, identificador, modelo, região);
- bateria (saúde, ciclos, capacidade, temperatura) e armazenamento;
- ativação e Buscar iPhone, **só como estado**, para registrar na entrada;
- panic logs, analisados pelo mesmo leitor de panic full da bancada.

O programa **só lê**: não restaura, não instala nada no aparelho, não apaga panic logs e
não mexe em Bloqueio de Ativação nem em Buscar iPhone.

A tela é a do site: atualizou o Academy, o programa já mostra a versão nova.

## Instalar
- **Mac:** baixe o zip do seu Mac (Apple Silicon = M1 em diante; Intel = anteriores),
  abra e arraste o *iFix Go Bancada* para Aplicativos. Na primeira vez, libere em
  Ajustes do Sistema › Privacidade e Segurança › Abrir Mesmo Assim.
- **Windows:** baixe o zip, extraia o *iFix Go Bancada.exe* e abra. Precisa do app
  **Apple Devices** (grátis, Microsoft Store), que é o driver da Apple para o iPhone.

## Nova versão
Mude `VERSAO` em `app/main.py` e envie para a `main`. O GitHub monta os arquivos e
publica em Releases como `v<VERSAO>`; o botão do Academy baixa sempre a mais nova.

O leitor de panic do Academy (`academy/panic-leitor.js` no site) é gerado da bancada com
`python tools/sync_panic.py <pasta do site>`.
