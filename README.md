# Monitor restock PS5

Un programma piccolo che gira sul tuo server Linux, dentro Docker, e ti scrive su Telegram appena una PS5 nuova torna acquistabile sulla pagina ufficiale italiana.

Di default controlla tre modelli nuovi, non le ricondizionate:

- [PS5 1TB con lettore disco](https://www.playstation.com/it-it/ps5/1-tb-disc/) (listino 649,99 €)
- [PS5 Digital Edition, 825 GB](https://www.playstation.com/it-it/ps5/digital-edition-825-gb/) (listino 599,99 €)
- [PS5 Pro da 2 TB](https://www.playstation.com/it-it/ps5/ps5-pro/buy-now/) (listino 899,99 €)

Ogni modello ha il suo stato e il suo messaggio, con il nome del modello.

## Prima di tutto, una cosa importante

L'avviso arriva entro una trentina di secondi da quando la pagina cambia stato. Le scorte, quando tornano, spesso finiscono in pochi secondi o in pochi minuti. Il monitor non compra al posto tuo.

Tieni il telefono con il suono delle notifiche di Telegram attivo. Sul computer o sul telefono resta già entrato nell'account PlayStation, con indirizzo e metodo di pagamento salvati, così quando arriva il messaggio ti basta aprire il link e confermare.

## Cosa ti serve

- Un computer Linux sempre acceso (un mini server, un NAS, un Raspberry Pi va bene) con Docker e Docker Compose installati.
- Telegram sul telefono.
- Dieci minuti la prima volta. Poi resta acceso da solo.

## 1. Crea il bot con BotFather

1. Apri Telegram e cerca `@BotFather` (quello con la spunta blu).
2. Premi **Avvia** e invia `/newbot`.
3. Scegli un nome, per esempio `Avviso PS5`.
4. Scegli uno username che finisca con `bot`, per esempio `avviso_ps5_mario_bot`. Se è occupato, BotFather te lo dice: provane un altro.
5. BotFather ti risponde con un **token**, una stringa lunga con i due punti in mezzo. Copiala. È la password del bot: non mandarla a nessuno e non metterla su git.

## 2. Scarica il progetto

Sul server:

```bash
git clone https://github.com/LorisBalsamo/ps5-restock-monitor.git ps5-restock
cd ps5-restock
```

## 3. Crea il file di configurazione

```bash
cp .env.example .env
```

Apri `.env` con un editor (per esempio `nano .env`) e incolla il token. `TELEGRAM_CHAT_ID` puoi lasciarlo vuoto: chi vuole gli avvisi di disponibilità scrive `/start` al bot. Mettilo se vuoi una chat da amministratore: lì arrivano anche l'avviso di avvio, i rallentamenti per blocco del sito e gli altri messaggi di servizio. Quei messaggi non vanno mai a chi si è iscritto con `/start`.

```bash
TELEGRAM_BOT_TOKEN=il-token-che-ti-ha-dato-BotFather
```

Salva. Il chat id lo aggiungi al passo dopo: per ora puoi lasciarlo vuoto.

## 4. Iscriviti

Apri Telegram, cerca il bot che hai appena creato, premi **Avvia** oppure manda `/start`. Il bot risponde che sei iscritto e ti dice lo stato delle console. Gli iscritti restano nel volume Docker, insieme allo stato del monitor, quindi un aggiornamento non li cancella.

`/status` mostra l'ultimo stato, `/stop` annulla l'iscrizione, `/help` elenca i comandi. Se qualcuno blocca il bot, quella chat viene tolta da sola.

Il chat id fisso non serve. Se lo vuoi lo stesso, nella cartella del progetto:

```bash
docker compose run --rm notifier get-chat-id
```

Copia il numero in `TELEGRAM_CHAT_ID`. Puoi metterne più di uno, separati da virgola. Quelle chat ricevono anche il messaggio di avvio; chi si iscrive con `/start` no.

## 5. Avvia il monitor

```bash
docker compose up -d
```

`-d` lo manda in background. Se il server si riavvia, il monitor riparte da solo (`restart: unless-stopped`).

## 6. Controlla che funzioni

I log:

```bash
docker compose logs -f notifier
```

Esci dalla vista dei log con Ctrl+C: il programma continua a girare.

Devi vedere queste cose:

1. Se hai messo `TELEGRAM_CHAT_ID`, su Telegram un messaggio **Monitor PS5 avviato** con i tre modelli e l'ora di Roma. Quel messaggio va solo alle chat scritte nel file, non a chi si è iscritto con `/start`: un riavvio del container non li disturba. Se il campo è vuoto, l'avvio non manda nulla ed è normale.
2. Chi vuole gli avvisi apre il bot e manda `/start`. Il bot conferma in italiano e dice se ogni console è disponibile o esaurita. `/status` ripete lo stato, `/stop` annulla l'iscrizione, `/help` elenca i comandi.
3. Nei log, una riga `Esaurita` per ciascun modello, a distanza di un paio di secondi l'una dall'altra. Oggi disco, Digital Edition e Pro sono esaurite, quindi è il risultato giusto. Non è un errore. Quando parte un messaggio vedi `Telegram inviato a N chat`. Se un restock cade nel periodo di cooldown vedi `Telegram non inviato (cooldown)`.

Esempio:

```text
2026-12-08 13:05:01 INFO Esaurita | Console PlayStation®5 - 1TB | https://www.playstation.com/it-it/ps5/1-tb-disc/ | segnale=unavailable_cta
2026-12-08 13:05:09 INFO Esaurita | Console PlayStation®5 Edizione Digitale - 825 GB | https://www.playstation.com/it-it/ps5/digital-edition-825-gb/ | segnale=unavailable_cta
2026-12-08 13:05:17 INFO Esaurita | Console PlayStation®5 Pro - 2 TB | https://www.playstation.com/it-it/ps5/ps5-pro/buy-now/ | segnale=unavailable_cta
```

Quando un modello torna disponibile arriva subito su Telegram un messaggio **DISPONIBILE** con il nome di quel modello, il prezzo se c'è, il link diretto e l'ora di Roma. Il primo avviso non aspetta: parte prima ancora di scrivere i log. Finché l'ultimo controllo è ancora disponibile, il monitor può rimandare l'avviso ogni 60 secondi, al massimo 3 volte in tutto, poi sta zitto.

Durante un restock la pagina di Sony cambia da un secondo all'altro, e a volte nella stessa pagina ci sono insieme il pulsante «acquista» e quello «esaurito». Il monitor conta come disponibile appena c'è un pulsante `ADD_TO_CART`, `BUY_NOW`, `PREORDER` o `IN_CART`. Non manda «Di nuovo esaurita» al primo controllo negativo: servono 5 controlli esauriti di fila e almeno 60 secondi dall'ultima volta in cui l'ha vista disponibile. Un controllo disponibile azzera quel conteggio. Dopo un avviso, per 5 minuti non ricomincia una nuova ondata per lo stesso modello, anche se nel frattempo torna esaurita e poi di nuovo disponibile. Nei log vedi `segnale=ADD_TO_CART/msgid_sign_in_to_order`, `conferma_esaurita=1/5` e `cooldown=...s`.

## 7. Aggiornare

Nella cartella del progetto:

```bash
git pull
docker compose up -d --build
```

Non serve modificare `.env` se `CHECK_INTERVAL_SECONDS` è ancora 5,5 (con jitter 0,5 e distanza 1,5): quel vecchio esempio diventa da solo 10 secondi, jitter 1 e distanza 3. Lo stato e gli iscritti con `/start` restano nel volume Docker.

## 8. Fermare

```bash
docker compose down
```

Il monitor si spegne. Il volume con lo stato resta. Per cancellare anche quello:

```bash
docker compose down -v
```

## Quali modelli

Di default ci sono i tre modelli nuovi. Per spegnerne uno, nel file `.env`:

```bash
WATCH_DISC=true
WATCH_DIGITAL=false
WATCH_PRO=true
```

Poi `docker compose up -d`. Le console ricondizionate non sono nell'elenco e non vanno aggiunte: sono un altro prodotto.

Per controllare altre pagine al posto di questi tre, scrivi gli indirizzi in `PRODUCT_URLS`, separati da virgola. Quella riga sostituisce i tre modelli. Usa solo indirizzi `https://`.

Se nel tuo `.env` c'è ancora solo

```bash
PRODUCT_URLS=https://www.playstation.com/it-it/ps5/1-tb-disc/
```

non devi cambiarlo: è il vecchio esempio e il monitor lo tratta come «usa i tre modelli». Per restare sul solo disco, togli quella riga e metti `WATCH_DIGITAL=false` e `WATCH_PRO=false`.

## Ogni quanto controlla

Ogni modello viene ricontrollato circa ogni 10 secondi, più o meno 1 secondo a caso, a qualsiasi ora. Con tre modelli il sito riceve una richiesta alla volta, circa ogni 3,3 secondi. `MIN_GAP_SECONDS` (default 3) è il minimo tra due richieste.

Le vecchie variabili `POLL_INTERVAL_SECONDS`, `HOT_INTERVAL_SECONDS` e `HOT_WINDOWS` non si usano più. Se sono rimaste nel file `.env` il programma le ignora e non si blocca.

La connessione verso PlayStation resta aperta e, se il sito lo consente, una pagina identica alla precedente non viene riscaricata per intero. Il messaggio Telegram parte appena lo stato cambia, prima di salvare i log e lo stato su disco.

Se PlayStation risponde 403, 429 o 503, o mostra un captcha, il monitor rallenta subito: prima circa 60 secondi, poi il doppio a ogni errore di fila, fino a un quarto d'ora. Ogni 503 resta nei log. L'avviso Telegram all'amministratore parte solo dopo 3 errori di fila (`PROTECTION_ALERT_AFTER`), non al primo 503 isolato. Il messaggio «risponde di nuovo in modo normale» parte solo se quell'avviso era stato mandato. Una pagina buona azzera il conteggio e dimezza l'attesa, finché il ritmo solito riprende. Non accorciare i tempi sotto questi default: il sito ha già risposto 503 a un ritmo più stretto.

Un messaggio al giorno («sono ancora acceso») è disponibile ma spento. Per accenderlo:

```bash
HEARTBEAT_ENABLED=true
HEARTBEAT_HOUR=9
```

L'ora è quella di Roma. Dopo le 9, una volta al giorno.

## Come capisce se è disponibile

Non usa la scritta schema.org `InStock`: quella pagina la mostra anche quando la console è esaurita.

Non usa neanche il prezzo restituito dall'API pubblica GraphQL: anche da esaurito risponde 649,99 €. La query che contiene davvero il pulsante di acquisto non è chiamabile senza login (`Query not whitelisted`).

Il programma legge quindi l'HTML della pagina, dove il sito ha già inserito i dati del pulsante:

- **Esaurita** quando il pulsante è di tipo `UNAVAILABLE`, oppure la scritta interna è `msgid_not_available_purchase` («Non disponibile per l'acquisto»). Sulla pagina di oggi c'è anche il testo «Scorte attualmente esaurite…».
- **Disponibile** appena compare un pulsante di acquisto (`ADD_TO_CART`, `BUY_NOW`, `PREORDER` o `IN_CART`), anche se nella stessa pagina c'è ancora un pulsante esaurito. Il prezzo, se c'è nel pulsante, viene messo nel messaggio. Il prezzo di listino da solo non basta.
- **Pagina cambiata** se per tre controlli di fila non trova né il pulsante esaurito né un pulsante di acquisto. In quel caso ti avvisa: il sito potrebbe aver cambiato struttura e il silenzio non va preso per «ancora esaurita».

## Variabili

| Variabile | Default | A cosa serve |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | vuoto | Token di @BotFather |
| `TELEGRAM_CHAT_ID` | vuoto | Facoltativo. Chat fisse: avvisi stock e anche i messaggi di servizio (avvio, blocchi, errori). Chi manda `/start` riceve solo gli avvisi di disponibilità |
| `WATCH_DISC` | true | PS5 1TB con lettore |
| `WATCH_DIGITAL` | true | PS5 Digital Edition 825 GB |
| `WATCH_PRO` | true | PS5 Pro 2 TB |
| `PRODUCT_URLS` | vuoto | Se lo compili con altri indirizzi, sostituisce i tre modelli |
| `CHECK_INTERVAL_SECONDS` | 10 | Secondi tra un controllo e il successivo dello stesso modello, sempre |
| `CHECK_JITTER_SECONDS` | 1 | Variazione casuale, in più o in meno |
| `MIN_GAP_SECONDS` | 3 | Minimo tra due richieste. Con 3 modelli fa circa una richiesta ogni 3,3 secondi |
| `PROTECTION_ALERT_AFTER` | 3 | Errori 403/429/503 di fila prima dell'avviso all'amministratore |
| `RENOTIFY_INTERVAL_SECONDS` | 60 | Ogni quanti secondi ripetere l'avviso, solo se l'ultimo controllo è disponibile |
| `RENOTIFY_MAX` | 3 | Quanti avvisi di disponibilità al massimo, primo incluso |
| `OUT_OF_STOCK_CONFIRM_CHECKS` | 5 | Controlli esauriti di fila prima di dire «esaurita» |
| `OUT_OF_STOCK_MIN_SECONDS` | 60 | Secondi minimi dall'ultima volta disponibile |
| `RESTOCK_COOLDOWN_SECONDS` | 300 | Pausa prima di una nuova ondata di avvisi per lo stesso modello |
| `HEARTBEAT_ENABLED` | false | Messaggio giornaliero «sono vivo» |
| `HEARTBEAT_HOUR` | 9 | Ora di Roma da cui può partire quel messaggio |
| `REQUEST_TIMEOUT_SECONDS` | 20 | Quanto aspettare la pagina prima di arrendersi |
| `FAILURE_THRESHOLD` | 5 | Errori di fila prima dell'avviso |
| `UNKNOWN_THRESHOLD` | 3 | Pagine illeggibili di fila prima dell'avviso «sito cambiato» |
| `BACKOFF_BASE_SECONDS` | 30 | Prima attesa dopo un errore |
| `BACKOFF_MAX_SECONDS` | 900 | Attesa massima dopo errori ripetuti |
| `STATE_PATH` | `/data/state.json` | File di memoria, già sul volume Docker |

## Se qualcosa non torna

- **Niente messaggio di avvio.** Controlla token e chat id, poi `docker compose logs notifier`. Se nei log c'è «Invio Telegram non riuscito», il token è rifiutato oppure il bot non può scrivere in quella chat: apri il bot e premi Avvia.
- **Nei log c'è sempre «Esaurita».** È lo stato vero finché Sony non rimette la console in vendita.
- **«bloccato temporaneamente».** PlayStation ha limitato questo server, o gli errori si sono ripetuti. Il monitor ha già rallentato e ti ha scritto una volta sola. Non riavviarlo di continuo: dopo risposte normali riprende da solo.
- **«possibile cambio del sito».** La pagina non ha più i segnali noti. Il monitor non indovina: meglio un avviso che un falso «disponibile».

## Per chi modifica il codice

I test non hanno bisogno di Docker né di Telegram:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Non ci sono librerie da installare: basta Python 3.12, quello dell'immagine `python:3.12-slim`.
