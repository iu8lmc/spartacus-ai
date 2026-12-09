//! spartacus-code (Rust): chiede a un modello di migliorare un file e mostra la modifica prima di scriverla.
//!
//! Motori:
//!   spartacuscode  (predefinito): la chat di Spartacus su 127.0.0.1:8090. Il file resta sul PC.
//!   claude: l'API di Anthropic. Il file esce dal PC: prima di ogni invio chiede conferma (--si la salta).
//!           La chiave è nella variabile d'ambiente ANTHROPIC_API_KEY.
//!
//! Comandi:
//!   spartacus-code ask  --file F "domanda"        risponde, non scrive nulla
//!   spartacus-code edit --file F "cosa cambiare"  mostra il diff e scrive solo dopo un sì
//!                                                 (copia dell'originale in --copie, predefinita in
//!                                                 %LOCALAPPDATA%\spartacus-code\copie)
//!
//! Le chiamate HTTP passano per `curl`, che è in Windows 10 e successivi e in Linux/macOS: così il programma non
//! include una pila TLS propria.

mod shell;

use serde_json::{json, Value};
use similar::{ChangeTag, TextDiff};
use std::fs;
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{SystemTime, UNIX_EPOCH};

const LIMITE: usize = 300_000;
pub(crate) const CLAUDE_URL: &str = "https://api.anthropic.com/v1/messages";
pub(crate) const CLAUDE_MODELLO: &str = "claude-sonnet-5-5";
const LOCALE_URL: &str = "http://127.0.0.1:8090/v1/chat/completions";
const SISTEMA: &str = "Sei un assistente di programmazione. Rispondi in italiano. Quando ti chiedono di modificare un file, \
restituisci il file completo modificato in un unico blocco di codice (```), senza altro codice. \
Non cambiare nulla che non serve alla richiesta.";

struct Args {
    comando: String,
    file: PathBuf,
    richiesta: String,
    motore: String,
    modello: String,
    si: bool,
    copie: PathBuf,
    motore_url: String,
}

fn usage() -> ! {
    eprintln!(
        "uso:\n  spartacus-code                       apre la shell interattiva\n  \
         spartacus-code ask  --file FILE \"richiesta\"\n  \
         spartacus-code edit --file FILE \"richiesta\"\n  \
         opzioni: [--motore spartacuscode|claude] [--modello NOME] [--si] [--copie DIR] [--motore-url URL]"
    );
    std::process::exit(2);
}

/// Senza argomenti, o con `shell`: sessione interattiva.
fn avvia_shell(v: &[String]) {
    let mut o = shell::Opzioni {
        motore: "spartacuscode".into(),
        modello: CLAUDE_MODELLO.into(),
        locale_url: LOCALE_URL.into(),
        si: false,
    };
    let mut i = if v.first().map(|s| s.as_str()) == Some("shell") {
        1
    } else {
        0
    };
    while i < v.len() {
        match v[i].as_str() {
            "--motore" => {
                o.motore = v.get(i + 1).cloned().unwrap_or_else(|| usage());
                i += 2;
            }
            "--modello" => {
                o.modello = v.get(i + 1).cloned().unwrap_or_else(|| usage());
                i += 2;
            }
            "--motore-url" => {
                o.locale_url = v.get(i + 1).cloned().unwrap_or_else(|| usage());
                i += 2;
            }
            "--si" => {
                o.si = true;
                i += 1;
            }
            _ => usage(),
        }
    }
    if o.motore != "spartacuscode" && o.motore != "locale" && o.motore != "claude" {
        usage();
    }
    shell::run(o);
}

fn parse() -> Args {
    let mut v: Vec<String> = std::env::args().skip(1).collect();
    if v.is_empty() {
        usage();
    }
    let comando = v.remove(0);
    if comando != "ask" && comando != "edit" {
        usage();
    }
    let mut a = Args {
        comando,
        file: PathBuf::new(),
        richiesta: String::new(),
        motore: "spartacuscode".into(),
        modello: CLAUDE_MODELLO.into(),
        si: false,
        copie: cartella_copie(),
        motore_url: LOCALE_URL.into(),
    };
    let mut have_file = false;
    let mut i = 0;
    while i < v.len() {
        let next = |i: usize| v.get(i + 1).cloned().unwrap_or_else(|| usage());
        match v[i].as_str() {
            "--file" => {
                a.file = PathBuf::from(next(i));
                have_file = true;
                i += 2;
            }
            "--motore" => {
                a.motore = next(i);
                i += 2;
            }
            "--modello" => {
                a.modello = next(i);
                i += 2;
            }
            "--copie" => {
                a.copie = PathBuf::from(next(i));
                i += 2;
            }
            "--motore-url" => {
                a.motore_url = next(i);
                i += 2;
            }
            "--si" => {
                a.si = true;
                i += 1;
            }
            s if s.starts_with("--") => usage(),
            s => {
                a.richiesta = s.to_string();
                i += 1;
            }
        }
    }
    if !have_file
        || a.richiesta.is_empty()
        || (a.motore != "spartacuscode" && a.motore != "locale" && a.motore != "claude")
    {
        usage();
    }
    a
}

/// Dove vanno le copie dei file prima di una modifica: nei dati dell'utente, non accanto all'eseguibile.
pub(crate) fn cartella_copie() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .or_else(|| std::env::var_os("XDG_DATA_HOME"))
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".local").join("share")))
        .unwrap_or_else(|| PathBuf::from("."));
    base.join("spartacus-code").join("copie")
}

fn leggi(p: &Path) -> (String, bool) {
    if !p.is_file() {
        die(&format!("File non trovato: {}", p.display()));
    }
    let dati = fs::read(p).unwrap_or_else(|e| die(&format!("Lettura fallita: {e}")));
    if dati.len() > LIMITE {
        die(&format!(
            "File troppo grande ({} byte, il limite è {LIMITE}).",
            dati.len()
        ));
    }
    if dati.contains(&0) {
        die("File binario: non lo modifico.");
    }
    let crlf = dati.windows(2).any(|w| w == b"\r\n");
    let testo = String::from_utf8(dati).unwrap_or_else(|_| die("File non UTF-8: non lo modifico."));
    (testo, crlf)
}

fn die(msg: &str) -> ! {
    eprintln!("{msg}");
    std::process::exit(1);
}

fn messaggi(richiesta: &str, nome: &str, testo: &str) -> Value {
    json!([
        {"role": "system", "content": SISTEMA},
        {"role": "user", "content": format!("File: {nome}\n\n```\n{testo}\n```\n\nRichiesta: {richiesta}")}
    ])
}

/// Invia un corpo JSON con curl (il corpo passa da stdin, non dalla riga di comando).
pub(crate) fn post(url: &str, headers: &[String], corpo: &Value) -> Result<Value, String> {
    let mut c = Command::new("curl");
    c.args([
        "-s",
        "-S",
        "--max-time",
        "1800",
        "-X",
        "POST",
        url,
        "-H",
        "Content-Type: application/json",
    ]);
    for h in headers {
        c.args(["-H", h.as_str()]);
    }
    c.args(["--data-binary", "@-"]);
    c.stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let mut figlio = c
        .spawn()
        .map_err(|e| format!("curl non disponibile: {e}"))?;
    figlio
        .stdin
        .take()
        .unwrap()
        .write_all(corpo.to_string().as_bytes())
        .map_err(|e| e.to_string())?;
    let out = figlio.wait_with_output().map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(format!(
            "connessione non riuscita: {}",
            String::from_utf8_lossy(&out.stderr).trim()
        ));
    }
    serde_json::from_slice(&out.stdout).map_err(|e| format!("risposta non valida: {e}"))
}

fn chiama_locale(msg: &Value, url: &str) -> String {
    let corpo = json!({"model": "x", "messages": msg, "max_tokens": 6000, "temperature": 0.2,
                       "chat_template_kwargs": {"enable_thinking": false}});
    let d = post(url, &[], &corpo).unwrap_or_else(|e| {
        die(&format!(
            "Il motore locale non risponde ({e}). La chat di Spartacus è accesa?"
        ))
    });
    d["choices"][0]["message"]["content"]
        .as_str()
        .unwrap_or("")
        .to_string()
}

fn chiama_claude(msg: &Value, modello: &str) -> String {
    let chiave = std::env::var("ANTHROPIC_API_KEY").unwrap_or_default();
    if chiave.is_empty() {
        die("Manca ANTHROPIC_API_KEY nell'ambiente. Nulla è stato inviato.");
    }
    let sistema = msg[0]["content"].as_str().unwrap_or("").to_string();
    let utente: Vec<Value> = msg
        .as_array()
        .unwrap()
        .iter()
        .filter(|m| m["role"] == "user")
        .cloned()
        .collect();
    let corpo =
        json!({"model": modello, "max_tokens": 8000, "system": sistema, "messages": utente});
    let headers = [
        format!("x-api-key: {chiave}"),
        "anthropic-version: 2023-06-01".to_string(),
    ];
    let d =
        post(CLAUDE_URL, &headers, &corpo).unwrap_or_else(|e| die(&format!("API di Claude: {e}")));
    if let Some(err) = d.get("error") {
        die(&format!("L'API di Claude ha risposto con un errore: {err}"));
    }
    d["content"]
        .as_array()
        .map(|b| {
            b.iter()
                .filter(|x| x["type"] == "text")
                .filter_map(|x| x["text"].as_str())
                .collect::<Vec<_>>()
                .join("")
        })
        .unwrap_or_default()
}

/// Vero quando l'utente ha premuto Ctrl+C durante una risposta del modello.
pub(crate) static INTERROMPI: std::sync::atomic::AtomicBool =
    std::sync::atomic::AtomicBool::new(false);
/// Il processo `curl` della risposta in corso, da fermare su Ctrl+C.
pub(crate) static FIGLIO_IN_CORSO: std::sync::Mutex<Option<u32>> = std::sync::Mutex::new(None);

/// Come `post`, ma legge la risposta riga per riga mentre arriva (streaming). Ogni riga va a `riga`.
/// Se l'utente interrompe con Ctrl+C, ferma `curl` e restituisce l'errore "interrotto".
pub(crate) fn post_stream(
    url: &str,
    headers: &[String],
    corpo: &Value,
    mut riga: impl FnMut(&str),
) -> Result<(), String> {
    use std::io::{BufRead, BufReader};
    use std::sync::atomic::Ordering;
    let mut c = Command::new("curl");
    c.args([
        "-s",
        "-S",
        "-N",
        "--max-time",
        "1800",
        "-X",
        "POST",
        url,
        "-H",
        "Content-Type: application/json",
    ]);
    for h in headers {
        c.args(["-H", h.as_str()]);
    }
    c.args(["--data-binary", "@-"]);
    c.stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let mut figlio = c
        .spawn()
        .map_err(|e| format!("curl non disponibile: {e}"))?;
    if let Ok(mut g) = FIGLIO_IN_CORSO.lock() {
        *g = Some(figlio.id());
    }
    figlio
        .stdin
        .take()
        .unwrap()
        .write_all(corpo.to_string().as_bytes())
        .map_err(|e| e.to_string())?;
    let uscita = figlio.stdout.take().unwrap();
    for linea in BufReader::new(uscita).lines() {
        if INTERROMPI.load(Ordering::Relaxed) {
            break;
        }
        riga(&linea.map_err(|e| e.to_string())?);
    }
    let stato = figlio.wait().map_err(|e| e.to_string())?;
    if let Ok(mut g) = FIGLIO_IN_CORSO.lock() {
        *g = None;
    }
    if INTERROMPI.load(Ordering::Relaxed) {
        return Err("interrotto".into());
    }
    if !stato.success() {
        let mut err = String::new();
        if let Some(mut s) = figlio.stderr.take() {
            let _ = s.read_to_string(&mut err);
        }
        return Err(format!("connessione non riuscita: {}", err.trim()));
    }
    Ok(())
}

pub(crate) fn conferma(domanda: &str) -> bool {
    print!("{domanda} [s/N] ");
    io::stdout().flush().ok();
    let mut r = String::new();
    io::stdin().read_line(&mut r).ok();
    matches!(
        r.trim().to_lowercase().as_str(),
        "s" | "si" | "sì" | "y" | "yes"
    )
}

/// Il blocco di codice più lungo della risposta: è il file modificato.
fn estrai_file(risposta: &str) -> Option<String> {
    let mut blocchi: Vec<String> = Vec::new();
    let mut corrente: Option<String> = None;
    for riga in risposta.lines() {
        if riga.trim_start().starts_with("```") {
            match corrente.take() {
                Some(b) => blocchi.push(b),
                None => corrente = Some(String::new()),
            }
        } else if let Some(b) = corrente.as_mut() {
            b.push_str(riga);
            b.push('\n');
        }
    }
    blocchi.into_iter().max_by_key(|b| b.len())
}

fn main() {
    let v: Vec<String> = std::env::args().skip(1).collect();
    if v.is_empty() || v[0] == "shell" || v[0].starts_with("--") {
        avvia_shell(&v);
        return;
    }
    let a = parse();
    let (testo, crlf) = leggi(&a.file);
    let nome = a
        .file
        .file_name()
        .map(|n| n.to_string_lossy().to_string())
        .unwrap_or_default();
    let msg = messaggi(&a.richiesta, &nome, &testo);

    let risposta = if a.motore == "claude" {
        println!(
            "ATTENZIONE: il file {nome} ({} byte) verrà inviato ad Anthropic (modello {}).",
            testo.len(),
            a.modello
        );
        if !a.si && !conferma("Inviare?") {
            die("Annullato. Nulla è stato inviato.");
        }
        chiama_claude(&msg, &a.modello)
    } else {
        chiama_locale(&msg, &a.motore_url)
    };

    if a.comando == "ask" {
        println!("{risposta}");
        return;
    }

    let Some(mut nuovo) = estrai_file(&risposta) else {
        println!("Il modello non ha restituito un file. Risposta:\n{risposta}");
        std::process::exit(1);
    };
    // stessa fine riga dell'originale, e CRLF se l'originale lo usa
    nuovo = format!(
        "{}{}",
        nuovo.trim_end_matches(['\r', '\n']),
        if testo.ends_with('\n') { "\n" } else { "" }
    );
    if crlf {
        nuovo = nuovo.replace("\r\n", "\n").replace('\n', "\r\n");
    }
    if nuovo == testo {
        println!("Nessuna modifica proposta.");
        return;
    }

    let diff = TextDiff::from_lines(testo.as_str(), nuovo.as_str());
    let (mut agg, mut tol) = (0, 0);
    println!("--- {nome} (attuale)\n+++ {nome} (proposta)");
    for op in diff.iter_all_changes() {
        let segno = match op.tag() {
            ChangeTag::Insert => {
                agg += 1;
                "+"
            }
            ChangeTag::Delete => {
                tol += 1;
                "-"
            }
            ChangeTag::Equal => " ",
        };
        let riga = op.value();
        print!("{segno}{riga}");
        if !riga.ends_with('\n') {
            println!();
        }
    }
    println!("\n{agg} righe aggiunte, {tol} tolte.");

    if !a.si && !conferma("Scrivere la modifica?") {
        println!("Non scritto.");
        return;
    }
    fs::create_dir_all(&a.copie).unwrap_or_else(|e| die(&format!("Cartella copie: {e}")));
    let stampa = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let stem = a
        .file
        .file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();
    let ext = a
        .file
        .extension()
        .map(|s| format!(".{}", s.to_string_lossy()))
        .unwrap_or_default();
    let copia = a.copie.join(format!("{stem}.{stampa}{ext}"));
    fs::copy(&a.file, &copia).unwrap_or_else(|e| die(&format!("Copia non riuscita: {e}")));
    fs::write(&a.file, nuovo).unwrap_or_else(|e| die(&format!("Scrittura non riuscita: {e}")));
    println!("Scritto. Originale salvato in {}", copia.display());
}
