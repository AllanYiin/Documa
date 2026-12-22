//! Optional scalar decision-tree traversal. No model loading, I/O or text handling.
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

enum Node {
    Test(usize, f64, usize, usize),
    Leaf(f64),
}

#[pyclass(frozen)]
struct Forest {
    trees: Vec<Vec<Node>>,
    width: usize,
}

#[pymethods]
impl Forest {
    #[new]
    fn new(trees: Vec<Vec<Bound<'_, PyAny>>>) -> PyResult<Self> {
        let mut compiled = Vec::new();
        let mut width = 0;
        for tree in trees {
            if tree.is_empty() {
                return Err(PyValueError::new_err("Empty tree"));
            }
            let mut nodes = Vec::with_capacity(tree.len());
            for (index, item) in tree.iter().enumerate() {
                if let Ok(value) = item.extract::<f64>() {
                    nodes.push(Node::Leaf(value));
                } else {
                    let (feature, threshold, left, right) =
                        item.extract::<(usize, f64, usize, usize)>()?;
                    if left <= index
                        || right <= index
                        || left >= tree.len()
                        || right >= tree.len()
                        || feature >= 1024
                    {
                        return Err(PyValueError::new_err("Invalid decision tree"));
                    }
                    width = width.max(feature + 1);
                    nodes.push(Node::Test(feature, threshold, left, right));
                }
            }
            compiled.push(nodes);
        }
        Ok(Self {
            trees: compiled,
            width,
        })
    }

    fn scores(&self, rows: Vec<Vec<f64>>) -> PyResult<Vec<f64>> {
        let mut results = Vec::with_capacity(rows.len());
        for row in rows {
            if row.len() < self.width {
                return Err(PyValueError::new_err("Insufficient columns"));
            }
            let mut total = 0.0;
            for tree in &self.trees {
                let mut i = 0;
                loop {
                    match tree[i] {
                        Node::Test(k, threshold, left, right) => {
                            i = if row[k] <= threshold { left } else { right };
                        }
                        Node::Leaf(value) => {
                            total += value;
                            break;
                        }
                    }
                }
            }
            results.push(total);
        }
        Ok(results)
    }
}

#[pymodule]
fn _reading_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Forest>()
}
