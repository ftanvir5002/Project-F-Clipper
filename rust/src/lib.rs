use std::any::Any;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::time::Instant;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;

const VERSION: &str = env!("CARGO_PKG_VERSION");
const MAX_BENCHMARK_ITERATIONS: u64 = 10_000_000;

fn panic_message(payload: &(dyn Any + Send)) -> String {
    if let Some(message) = payload.downcast_ref::<&str>() {
        (*message).to_owned()
    } else if let Some(message) = payload.downcast_ref::<String>() {
        message.clone()
    } else {
        "non-string panic payload".to_owned()
    }
}

fn guarded<T>(operation: impl FnOnce() -> PyResult<T>) -> PyResult<T> {
    match catch_unwind(AssertUnwindSafe(operation)) {
        Ok(result) => result,
        Err(payload) => Err(PyRuntimeError::new_err(format!(
            "Rust engine caught a panic: {}",
            panic_message(payload.as_ref())
        ))),
    }
}

fn validate_iterations(iterations: u64) -> PyResult<()> {
    if iterations == 0 || iterations > MAX_BENCHMARK_ITERATIONS {
        return Err(PyValueError::new_err(format!(
            "iterations must be between 1 and {MAX_BENCHMARK_ITERATIONS}"
        )));
    }
    Ok(())
}

fn benchmark_work(iterations: u64) -> u64 {
    let mut value = 0xF_C11_9901_2026_u64;
    for _ in 0..iterations {
        value = value
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1_442_695_040_888_963_407);
        std::hint::black_box(value);
    }
    value
}

#[pyfunction]
fn initialize() -> PyResult<bool> {
    guarded(|| Ok(true))
}

#[pyfunction]
fn get_version() -> String {
    VERSION.to_owned()
}

#[pyfunction]
#[pyo3(signature = (iterations=100_000))]
fn run_benchmark(iterations: u64) -> PyResult<(u64, f64, u64)> {
    guarded(|| {
        validate_iterations(iterations)?;
        let start = Instant::now();
        let checksum = benchmark_work(iterations);
        let elapsed_seconds = start.elapsed().as_secs_f64();
        Ok((iterations, elapsed_seconds, checksum))
    })
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(initialize, module)?)?;
    module.add_function(wrap_pyfunction!(get_version, module)?)?;
    module.add_function(wrap_pyfunction!(run_benchmark, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn benchmark_is_repeatable() {
        assert_eq!(benchmark_work(100), benchmark_work(100));
    }

    #[test]
    fn invalid_benchmark_size_is_rejected() {
        assert!(validate_iterations(0).is_err());
        assert!(validate_iterations(MAX_BENCHMARK_ITERATIONS + 1).is_err());
        assert!(validate_iterations(1).is_ok());
    }

    #[test]
    fn rust_panic_is_converted_to_python_error() {
        Python::initialize();
        Python::attach(|_py| {
            let result: PyResult<()> = guarded(|| panic!("controlled panic test"));
            let error = result.expect_err("panic should become a PyErr");
            assert!(error.is_instance_of::<PyRuntimeError>(_py));
            assert!(error.to_string().contains("caught a panic"));
            assert!(error.to_string().contains("controlled panic test"));
        });
    }
}
