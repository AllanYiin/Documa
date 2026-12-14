//! Presentation MathML. Tag and attribute names are controlled here, never by the input.
use crate::ast::Expr;
use office_core::{Result, check_limit};

struct Writer {
    xml: String,
    limit: usize,
}

pub fn write(tree: &Expr<'_>, display: bool, limit: usize) -> Result<String> {
    let mode = if display { "block" } else { "inline" };
    let mut w = Writer {
        xml: format!(r#"<math xmlns="http://www.w3.org/1998/Math/MathML" display="{mode}">"#),
        limit,
    };
    w.emit(tree)?;
    w.xml.push_str("</math>");
    w.check()?;
    Ok(w.xml)
}

impl Writer {
    fn check(&self) -> Result<()> {
        check_limit(self.xml.len(), self.limit, "math bytes")
    }
    fn start(&mut self, tag: &str) {
        self.xml.push('<');
        self.xml.push_str(tag);
        self.xml.push('>');
    }
    fn end(&mut self, tag: &str) {
        self.xml.push_str("</");
        self.xml.push_str(tag);
        self.xml.push('>');
    }
    fn leaf(&mut self, tag: &str, value: &str) -> Result<()> {
        self.start(tag);
        for c in value.chars() {
            match c {
                '<' => self.xml.push_str("&lt;"),
                '>' => self.xml.push_str("&gt;"),
                '&' => self.xml.push_str("&amp;"),
                '\t' | '\n' | '\r' => self.xml.push(c),
                '\0'..='\u{1f}' | '\u{fffe}' | '\u{ffff}' => self.xml.push('\u{fffd}'),
                _ => self.xml.push(c),
            }
            self.check()?;
        }
        self.end(tag);
        self.check()
    }
    fn op(&mut self, s: &str) -> Result<()> {
        self.leaf("mo", s)
    }
    fn atom(&mut self, s: &str) -> Result<()> {
        if !s.is_empty() && s.parse::<f64>().is_ok() {
            return self.leaf("mn", s);
        }
        if s.chars().all(char::is_alphabetic) {
            return self.leaf("mi", s);
        }
        self.start("mrow");
        for c in s.chars() {
            let tag = if c.is_ascii_digit() {
                "mn"
            } else if c.is_alphabetic() {
                "mi"
            } else {
                "mo"
            };
            self.leaf(tag, c.encode_utf8(&mut [0; 4]))?;
        }
        self.end("mrow");
        Ok(())
    }
    fn emit(&mut self, e: &Expr<'_>) -> Result<()> {
        use Expr::*;
        match e {
            Atom(s) => self.atom(s)?,
            Glyph(c) => self.atom(c.encode_utf8(&mut [0; 4]))?,
            Text(s) => self.leaf("mtext", s)?,
            Ref(s) | Name(s) => self.leaf("mi", s)?,
            Missing => self.xml.push_str("<mrow/>"),
            Integer(n) => self.leaf("mn", &n.to_string())?,
            Cases(rows) => {
                self.start("mrow");
                self.op("{")?;
                self.start("mtable");
                for (body, condition) in rows {
                    self.start("mtr");
                    for x in [body, condition] {
                        self.start("mtd");
                        self.emit(x)?;
                        self.end("mtd");
                    }
                    self.end("mtr");
                }
                self.end("mtable");
                self.end("mrow");
            }
            Row(parts) => {
                self.start("mrow");
                for x in parts {
                    self.emit(x)?;
                }
                self.end("mrow");
            }
            Group(x) => {
                self.start("mrow");
                self.op("(")?;
                self.emit(x)?;
                self.op(")")?;
                self.end("mrow");
            }
            Unary(op, x) => {
                self.start("mrow");
                if !matches!(*op, "%" | "#") {
                    self.op(op)?;
                }
                self.emit(x)?;
                if matches!(*op, "%" | "#") {
                    self.op(op)?;
                }
                self.end("mrow");
            }
            Binary("/", a, b) | Fraction(a, b) => {
                self.start("mfrac");
                self.emit(a)?;
                self.emit(b)?;
                self.end("mfrac");
            }
            Binary("^", a, b) => {
                self.start("msup");
                if matches!(**a, Unary(..) | Binary("^", ..)) {
                    self.start("mrow");
                    self.op("(")?;
                    self.emit(a)?;
                    self.op(")")?;
                    self.end("mrow");
                } else {
                    self.emit(a)?;
                }
                self.emit(b)?;
                self.end("msup");
            }
            Binary(op, a, b) => {
                self.start("mrow");
                self.emit(a)?;
                self.op(match *op {
                    "*" => "⋅",
                    "<>" => "≠",
                    ">=" => "≥",
                    "<=" => "≤",
                    _ => op,
                })?;
                self.emit(b)?;
                self.end("mrow");
            }
            Function(name, args) => {
                self.start("mrow");
                self.leaf("mi", name)?;
                self.op("(")?;
                for (i, arg) in args.iter().enumerate() {
                    if i > 0 {
                        self.op(",")?;
                    }
                    self.emit(arg)?;
                }
                self.op(")")?;
                self.end("mrow");
            }
            Root { body, degree } => {
                let tag = if degree.is_some() { "mroot" } else { "msqrt" };
                self.start(tag);
                self.emit(body)?;
                if let Some(d) = degree {
                    self.emit(d)?;
                }
                self.end(tag);
            }
            Script { base, sub, sup } => {
                let tag = match (sub, sup) {
                    (Some(_), Some(_)) => "msubsup",
                    (Some(_), None) => "msub",
                    _ => "msup",
                };
                self.start(tag);
                self.emit(base)?;
                if let Some(x) = sub {
                    self.emit(x)?;
                }
                if let Some(x) = sup {
                    self.emit(x)?;
                }
                self.end(tag);
            }
            Fence {
                open,
                body,
                sep,
                close,
            } => {
                self.start("mrow");
                if !open.is_empty() {
                    self.op(open)?;
                }
                for (i, arg) in body.iter().enumerate() {
                    if i != 0 && !sep.is_empty() {
                        self.op(sep)?;
                    }
                    self.emit(arg)?;
                }
                if !close.is_empty() {
                    self.op(close)?;
                }
                self.end("mrow");
            }
            Call(name, arg) => {
                self.start("mrow");
                self.emit(name)?;
                if !arg.is_fenced() {
                    self.op("(")?;
                }
                self.emit(arg)?;
                if !arg.is_fenced() {
                    self.op(")")?;
                }
                self.end("mrow");
            }
            Nary {
                symbol,
                lower,
                upper,
                body,
            } => {
                let tag = match (lower, upper) {
                    (Some(_), Some(_)) => "munderover",
                    (Some(_), None) => "munder",
                    (None, Some(_)) => "mover",
                    _ => "mrow",
                };
                self.start("mrow");
                self.start(tag);
                self.op(symbol)?;
                if let Some(x) = lower {
                    self.emit(x)?;
                }
                if let Some(x) = upper {
                    self.emit(x)?;
                }
                self.end(tag);
                self.emit(body)?;
                self.end("mrow");
            }
            Limit { base, bound, upper } => {
                let tag = if *upper { "mover" } else { "munder" };
                self.start(tag);
                self.emit(base)?;
                self.emit(bound)?;
                self.end(tag);
            }
            Accent { mark, body } => {
                let tag = if *mark == "_" { "munder" } else { "mover" };
                self.start(tag);
                self.emit(body)?;
                self.op(mark)?;
                self.end(tag);
            }
            Grid { rows, .. } => {
                self.start("mtable");
                for row in rows {
                    self.start("mtr");
                    for x in row {
                        self.start("mtd");
                        self.emit(x)?;
                        self.end("mtd");
                    }
                    self.end("mtr");
                }
                self.end("mtable");
            }
        }
        self.check()
    }
}
