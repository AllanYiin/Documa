use crate::ast::Expr;
use office_core::{Result, check_limit};

pub fn write(tree: &Expr<'_>, limit: usize) -> Result<String> {
    let mut out = String::new();
    emit(tree, &mut out, limit)?;
    Ok(out)
}

fn emit(tree: &Expr<'_>, out: &mut String, limit: usize) -> Result<()> {
    let group = |arg: &Expr<'_>, out: &mut String| -> Result<()> {
        out.push('{');
        emit(arg, out, limit)?;
        out.push('}');
        Ok(())
    };
    let scripts = |sub: &Option<Box<Expr<'_>>>,
                   sup: &Option<Box<Expr<'_>>>,
                   out: &mut String|
     -> Result<()> {
        if let Some(s) = sub {
            out.push('_');
            group(s, out)?;
        }
        if let Some(s) = sup {
            out.push('^');
            group(s, out)?;
        }
        Ok(())
    };
    match tree {
        Expr::Missing => (),
        Expr::Glyph(c) => emit(&Expr::Atom(c.encode_utf8(&mut [0; 4])), out, limit)?,
        Expr::Integer(n) => out.push_str(&n.to_string()),
        Expr::Cases(rows) => {
            out.push_str(r"\begin{cases}");
            for (i, (body, condition)) in rows.iter().enumerate() {
                if i > 0 {
                    out.push_str(r"\\");
                }
                emit(body, out, limit)?;
                out.push('&');
                emit(condition, out, limit)?;
            }
            out.push_str(r"\end{cases}");
        }
        Expr::Ref(s) | Expr::Name(s) => {
            out.push_str(r"\mathrm{");
            emit(&Expr::Atom(s), out, limit)?;
            out.push('}');
        }
        Expr::Group(e) => {
            out.push('(');
            emit(e, out, limit)?;
            out.push(')');
        }
        Expr::Unary(op, e) => {
            if matches!(*op, "%" | "#") {
                emit(e, out, limit)?;
                out.push('\\');
                out.push_str(op);
            } else {
                out.push_str(op);
                emit(e, out, limit)?;
            }
        }
        Expr::Binary("/", a, b) => {
            out.push_str(r"\frac");
            group(a, out)?;
            group(b, out)?;
        }
        Expr::Binary("^", a, b) => {
            let paren = matches!(**a, Expr::Unary(..) | Expr::Binary("^", ..));
            if paren {
                out.push('(');
            }
            emit(a, out, limit)?;
            if paren {
                out.push(')');
            }
            out.push('^');
            group(b, out)?;
        }
        Expr::Binary(":", a, b) if matches!((&**a, &**b), (Expr::Ref(_), Expr::Ref(_))) => {
            if let (Expr::Ref(start), Expr::Ref(end)) = (&**a, &**b) {
                out.push_str(r"\mathrm{");
                emit(&Expr::Atom(start), out, limit)?;
                out.push(':');
                emit(&Expr::Atom(end), out, limit)?;
                out.push('}');
            }
        }
        Expr::Binary(op, a, b) => {
            emit(a, out, limit)?;
            out.push_str(match *op {
                "*" => r"\cdot ",
                "&" => r"\&",
                " " => r"\ ",
                "<>" => r"\ne ",
                ">=" => r"\ge ",
                "<=" => r"\le ",
                _ => op,
            });
            emit(b, out, limit)?;
        }
        Expr::Function(name, args) => {
            out.push_str(r"\operatorname");
            group(&Expr::Atom(name), out)?;
            out.push('(');
            for (i, arg) in args.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                emit(arg, out, limit)?;
            }
            out.push(')');
        }
        Expr::Text(s) | Expr::Atom(s) => {
            let text = matches!(tree, Expr::Text(_));
            if text {
                out.push_str(r"\text{");
            }
            for ch in s.chars() {
                match ch {
                    '\\' if text => out.push_str(r"\textbackslash{}"),
                    '^' if text => out.push_str(r"\textasciicircum{}"),
                    '~' if text => out.push_str(r"\textasciitilde{}"),
                    '−' if !text => out.push('-'),
                    '×' if !text => out.push_str(r"\times{}"),
                    '≤' if !text => out.push_str(r"\le{}"),
                    '≥' if !text => out.push_str(r"\ge{}"),
                    'π' if !text && *s == "π" => out.push_str(r"\pi"),
                    'π' if !text => out.push_str(r"\pi{}"),
                    '→' if !text => out.push_str(r"\to "),
                    '\\' => out.push_str(r"\backslash{}"),
                    ' ' if !text => out.push_str(r"\ "),
                    '{' | '}' | '#' | '$' | '%' | '&' | '_' => {
                        out.push('\\');
                        out.push(ch);
                    }
                    '^' => out.push_str(r"\text{\textasciicircum}"),
                    '~' => out.push_str(r"\text{\textasciitilde}"),
                    _ => out.push(ch),
                }
                check_limit(out.len(), limit, "math bytes")?;
            }
            if text {
                out.push('}');
            }
        }
        Expr::Root { body, degree } => {
            out.push_str(r"\sqrt");
            if let Some(d) = degree {
                out.push('[');
                emit(d, out, limit)?;
                out.push(']');
            }
            group(body, out)?;
        }
        Expr::Script { base, sub, sup } => {
            if matches!(**base, Expr::Glyph(_))
                || base.simple_atom().is_some_and(|s| s.chars().count() == 1)
            {
                emit(base, out, limit)?;
            } else {
                group(base, out)?;
            }
            scripts(sub, sup, out)?;
        }
        Expr::Fence {
            open,
            body,
            sep,
            close,
        } => {
            out.push_str(r"\left");
            out.push_str(delimiter(open));
            for (idx, e) in body.iter().enumerate() {
                if idx != 0 {
                    out.push_str(delimiter(sep));
                }
                emit(e, out, limit)?;
            }
            out.push_str(r"\right");
            out.push_str(delimiter(close));
        }
        Expr::Call(name, arg) => {
            match name.simple_atom() {
                Some(s @ ("sin" | "cos" | "tan" | "log" | "ln" | "exp" | "min" | "max")) => {
                    out.push('\\');
                    out.push_str(s);
                }
                _ => {
                    out.push_str(r"\operatorname");
                    group(name, out)?;
                }
            }
            if arg.is_fenced() {
                emit(arg, out, limit)?;
            } else {
                out.push('(');
                emit(arg, out, limit)?;
                out.push(')');
            }
        }
        Expr::Grid { rows, aligned } => {
            let env = if *aligned { "aligned" } else { "matrix" };
            out.push_str(r"\begin{");
            out.push_str(env);
            out.push('}');
            for (r, row) in rows.iter().enumerate() {
                if r > 0 {
                    out.push_str(r"\\");
                }
                for (c, entry) in row.iter().enumerate() {
                    if c > 0 {
                        out.push('&');
                    }
                    emit(entry, out, limit)?;
                }
            }
            out.push_str(r"\end{");
            out.push_str(env);
            out.push('}');
        }
        Expr::Limit { base, bound, upper } => {
            if base.simple_atom() == Some("lim") {
                out.push_str(r"\lim");
            } else {
                out.push_str(r"\mathop");
                group(base, out)?;
                out.push_str(r"\limits");
            }
            out.push(if *upper { '^' } else { '_' });
            group(bound, out)?;
        }
        Expr::Accent { mark, body } => {
            out.push_str(match *mark {
                "_" => r"\underline",
                "¯" => r"\bar",
                "˙" => r"\dot",
                "¨" => r"\ddot",
                "→" => r"\vec",
                "~" => r"\tilde",
                _ => r"\hat",
            });
            group(body, out)?;
        }
        Expr::Nary {
            symbol,
            lower,
            upper,
            body,
        } => {
            out.push_str(match *symbol {
                "∑" => r"\sum",
                "∏" => r"\prod",
                "∬" => r"\iint",
                "∭" => r"\iiint",
                "∮" => r"\oint",
                _ => r"\int",
            });
            scripts(lower, upper, out)?;
            out.push(' ');
            emit(body, out, limit)?;
        }
        Expr::Row(parts) => {
            for part in parts {
                emit(part, out, limit)?;
            }
        }
        Expr::Fraction(n, d) => {
            out.push_str(r"\frac{");
            emit(n, out, limit)?;
            out.push_str("}{");
            emit(d, out, limit)?;
            out.push('}');
        }
    }
    check_limit(out.len(), limit, "math bytes")
}

fn delimiter(s: &str) -> &str {
    match s {
        "{" => r"\{",
        "}" => r"\}",
        "" => ".",
        _ => s,
    }
}
