//! Flat, validated numerical trees. The runtime never executes learned code.
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use serde_json::Value;

struct Node {
    column: u16,
    left: u16,
    right: u16,
    value: f64,
}
#[derive(Default)]
pub struct Forest(Vec<Vec<Node>>);

impl Forest {
    pub fn parse(raw: &Value, width: usize) -> PyResult<Self> {
        let invalid = || PyValueError::new_err("Invalid numeric tree");
        if raw.is_null() {
            return Ok(Self::default());
        }
        let mut result = vec![];
        for tree in raw.as_array().ok_or_else(invalid)? {
            let rows = tree.as_array().ok_or_else(invalid)?;
            if rows.is_empty() || rows.len() > u16::MAX as usize {
                return Err(invalid());
            }
            let mut nodes = Vec::with_capacity(rows.len());
            for (i, r) in rows.iter().enumerate() {
                if let Some(value) = r.as_f64() {
                    nodes.push(Node {
                        column: u16::MAX,
                        left: 0,
                        right: 0,
                        value,
                    });
                } else {
                    let col = r[0].as_u64().ok_or_else(invalid)?;
                    let value = r[1].as_f64().ok_or_else(invalid)?;
                    let a = r[2].as_u64().ok_or_else(invalid)?;
                    let b = r[3].as_u64().ok_or_else(invalid)?;
                    if col >= width as u64
                        || a <= i as u64
                        || b <= i as u64
                        || a >= rows.len() as u64
                        || b >= rows.len() as u64
                    {
                        return Err(invalid());
                    }
                    nodes.push(Node {
                        column: col as u16,
                        left: a as u16,
                        right: b as u16,
                        value,
                    });
                }
            }
            result.push(nodes);
        }
        Ok(Self(result))
    }
    pub fn score(&self, row: &[f32]) -> f32 {
        let mut total = 0.0;
        for tree in &self.0 {
            let mut node = &tree[0];
            while node.column != u16::MAX {
                let test = row[node.column as usize] as f64 <= node.value;
                node = &tree[if test { node.left } else { node.right } as usize];
            }
            total += node.value;
        }
        total as f32
    }
}
