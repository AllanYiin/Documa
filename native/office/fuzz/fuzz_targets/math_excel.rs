#![no_main]
use libfuzzer_sys::fuzz_target;
fuzz_target!(|data: &[u8]| office_math::fuzzing::excel(data));
