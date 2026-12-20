use std::io::{self, Write};
use std::f64::consts::{PI, E};

fn main() {
    println!("╔══════════════════════════════════════════╗");
    println!("║   Calcolatrice Scientifica - Spartacus   ║");
    println!("╚══════════════════════════════════════════╝");
    println!();
    println!("Operatori disponibili:");
    println!("  +  -  *  /  ^  (potenza)  % (modulo)");
    println!("  sqrt(n)  cbrt(n)  log(n)  ln(n)  exp(n)");
    println!("  sin(n)  cos(n)  tan(n)  asin(n)  acos(n)  atan(n)");
    println!("  abs(n)  fact(n)  round(n)  floor(n)  ceil(n)");
    println!("  pi  e  (costanti)");
    println!();
    println!("Esempi: sqrt(144)  sin(pi/2)  log(100)  fact(5)");
    println!("Scrivi 'esci' o 'quit' per uscire.");
    println!();

    loop {
        print!("📐 calcolatrice> ");
        io::stdout().flush().unwrap();

        let mut input = String::new();
        if io::stdin().read_line(&mut input).is_err() {
            eprintln!("Errore di lettura.");
            continue;
        }

        let input = input.trim();

        if input.is_empty() {
            continue;
        }

        match input.to_lowercase().as_str() {
            "esci" | "quit" | "exit" | "q" => {
                println!("👋 Arrivederci!");
                break;
            }
            "help" | "?" => {
                println!("\n  Comandi: sqrt, cbrt, log, ln, exp, sin, cos, tan,");
                println!("           asin, acos, atan, abs, fact, round, floor, ceil");
                println!("  Costanti: pi, e");
                println!("  Operatori: + - * / ^ %");
                println!("  Esempio: sqrt(144) + sin(pi/2) * 10\n");
                continue;
            }
            _ => {}
        }

        match calcola(input) {
            Ok(risultato) => {
                println!("   ➡️  {} = {}", input, formatta(risultato));
            }
            Err(err) => {
                println!("   ❌ Errore: {}", err);
            }
        }
    }
}

fn formatta(val: f64) -> String {
    if val.fract() == 0.0 && val.abs() < 1e15 {
        format!("{}", val as i64)
    } else {
        format!("{:.10}", val).trim_end_matches('0').to_string()
    }
}

fn calcola(expr: &str) -> Result<f64, String> {
    let expr = expr.replace(" ", "");
    let (valore, resto) = esprime(&expr)?;
    if !resto.is_empty() {
        return Err(format!("Espressione non valida: resto '{}' non riconosciuto", resto));
    }
    Ok(valore)
}

// esprime: gestisce addizione e sottrazione (priorità bassa)
fn esprime(expr: &str) -> Result<(f64, String), String> {
    let (mut left, mut rest) = termine(&expr)?;

    loop {
        if rest.starts_with('+') {
            let (right, r) = termine(&rest[1..])?;
            left += right;
            rest = r;
        } else if rest.starts_with('-') {
            let (right, r) = termine(&rest[1..])?;
            left -= right;
            rest = r;
        } else {
            break;
        }
    }

    Ok((left, rest))
}

// termine: gestisce moltiplicazione, divisione e modulo (priorità media)
fn termine(expr: &str) -> Result<(f64, String), String> {
    let (mut left, mut rest) = potenza(&expr)?;

    loop {
        if rest.starts_with('*') {
            let (right, r) = potenza(&rest[1..])?;
            left *= right;
            rest = r;
        } else if rest.starts_with('/') {
            let (right, r) = potenza(&rest[1..])?;
            if right == 0.0 {
                return Err("Divisione per zero!".to_string());
            }
            left /= right;
            rest = r;
        } else if rest.starts_with('%') {
            let (right, r) = potenza(&rest[1..])?;
            if right == 0.0 {
                return Err("Modulo per zero!".to_string());
            }
            left %= right;
            rest = r;
        } else {
            break;
        }
    }

    Ok((left, rest))
}

// potenza: gestisce ^ (priorità alta, associatività a destra)
fn potenza(expr: &str) -> Result<(f64, String), String> {
    let (base, rest) = unary(&expr)?;

    if rest.starts_with('^') {
        let (esp, r) = potenza(&rest[1..])?;
        let risultato = base.powf(esp);
        if risultato.is_nan() {
            return Err("Potenza non valida (risultato NaN)".to_string());
        }
        Ok((risultato, r))
    } else {
        Ok((base, rest))
    }
}

// unary: gestisce segno meno unario
fn unary(expr: &str) -> Result<(f64, String), String> {
    if let Some(rest) = expr.strip_prefix('-') {
        let (val, r) = unary(rest)?;
        Ok((-val, r))
    } else if let Some(rest) = expr.strip_prefix('+') {
        unary(rest)
    } else {
        atom(expr)
    }
}

// atom: numeri, costanti, funzioni e parentesi
fn atom(expr: &str) -> Result<(f64, String), String> {
    // Parentesi
    if expr.starts_with('(') {
        let (val, rest) = esprime(&expr[1..])?;
        if rest.starts_with(')') {
            return Ok((val, rest[1..].to_string()));
        } else {
            return Err("Parentesi chiusa mancante".to_string());
        }
    }

    // Funzioni con parentesi
    let funzioni: &[(&str, fn(f64) -> f64)] = &[
        ("sqrt", |x| x.sqrt()),
        ("cbrt", |x| x.cbrt()),
        ("log", |x| x.log10()),
        ("ln", |x| x.ln()),
        ("exp", |x| x.exp()),
        ("sin", |x| x.sin()),
        ("cos", |x| x.cos()),
        ("tan", |x| x.tan()),
        ("asin", |x| x.asin()),
        ("acos", |x| x.acos()),
        ("atan", |x| x.atan()),
        ("abs", |x| x.abs()),
        ("round", |x| x.round()),
        ("floor", |x| x.floor()),
        ("ceil", |x| x.ceil()),
        ("fact", fattoriale),
    ];

    for &(nome, func) in funzioni {
        if expr.starts_with(nome) {
            let dopo_nome = &expr[nome.len()..];
            if dopo_nome.starts_with('(') {
                let (val, rest) = esprime(&dopo_nome[1..])?;
                if rest.starts_with(')') {
                    let risultato = func(val);
                    if risultato.is_nan() {
                        return Err(format!("Funzione '{}' non definita per questo input", nome));
                    }
                    return Ok((risultato, rest[1..].to_string()));
                } else {
                    return Err(format!("Parentesi chiusa mancante dopo '{}'", nome));
                }
            }
        }
    }

    // Costanti
    if expr.starts_with("pi") && !expr[2..].starts_with(|c: char| c.is_alphanumeric()) {
        return Ok((PI, expr[2..].to_string()));
    }
    if expr.starts_with('e') && !expr[1..].starts_with(|c: char| c.is_alphanumeric()) {
        return Ok((E, expr[1..].to_string()));
    }

    // Numero
    let mut num_str = String::new();
    let mut punti = false;

    for c in expr.chars() {
        if c.is_ascii_digit() {
            num_str.push(c);
        } else if c == '.' && !punti {
            punti = true;
            num_str.push(c);
        } else {
            break;
        }
    }

    if num_str.is_empty() {
        return Err(format!("Carattere non riconosciuto: '{}'", expr.chars().next().unwrap_or('?')));
    }

    let num: f64 = num_str.parse().map_err(|_| format!("Numero non valido: '{}'", num_str))?;
    Ok((num, expr[num_str.len()..].to_string()))
}

fn fattoriale(n: f64) -> f64 {
    if n < 0.0 || n.fract() != 0.0 {
        return f64::NAN;
    }
    if n > 170.0 {
        return f64::INFINITY;
    }
    let n = n as u32;
    if n <= 1 {
        1.0
    } else {
        (1..=n).map(|i| i as f64).product()
    }
}
