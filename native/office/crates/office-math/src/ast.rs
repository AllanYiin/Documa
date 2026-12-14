pub enum Expr<'a> {
    Atom(&'a str),
    Glyph(char),
    Text(&'a str),
    Ref(&'a str),
    Name(&'a str),
    Missing,
    Integer(u32),
    Cases(Vec<(Expr<'a>, Expr<'a>)>),
    Grid {
        rows: Vec<Vec<Expr<'a>>>,
        aligned: bool,
    },
    Limit {
        base: Box<Expr<'a>>,
        bound: Box<Expr<'a>>,
        upper: bool,
    },
    Accent {
        mark: &'a str,
        body: Box<Expr<'a>>,
    },
    Group(Box<Expr<'a>>),
    Unary(&'a str, Box<Expr<'a>>),
    Binary(&'a str, Box<Expr<'a>>, Box<Expr<'a>>),
    Function(&'a str, Vec<Expr<'a>>),
    Row(Vec<Expr<'a>>),
    Fraction(Box<Expr<'a>>, Box<Expr<'a>>),
    Root {
        body: Box<Expr<'a>>,
        degree: Option<Box<Expr<'a>>>,
    },
    Script {
        base: Box<Expr<'a>>,
        sub: Option<Box<Expr<'a>>>,
        sup: Option<Box<Expr<'a>>>,
    },
    Fence {
        open: &'a str,
        body: Vec<Expr<'a>>,
        sep: &'a str,
        close: &'a str,
    },
    Call(Box<Expr<'a>>, Box<Expr<'a>>),
    Nary {
        symbol: &'a str,
        lower: Option<Box<Expr<'a>>>,
        upper: Option<Box<Expr<'a>>>,
        body: Box<Expr<'a>>,
    },
}

impl<'a> Expr<'a> {
    fn only(&self) -> &Self {
        if let Self::Row(row) = self
            && let [one] = row.as_slice()
        {
            one.only()
        } else {
            self
        }
    }
    pub fn simple_atom(&self) -> Option<&'a str> {
        match self.only() {
            Self::Atom(s) => Some(s),
            _ => None,
        }
    }
    pub fn is_fenced(&self) -> bool {
        matches!(self.only(), Self::Fence { .. })
    }
}

pub enum Failure {
    Unsupported,
    Invalid,
}
