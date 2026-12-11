use crate::io_error;
use office_core::{OfficeError, Result};
use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

#[derive(Debug, Eq, Hash, PartialEq)]
struct FileIdentity(u64, u128);

#[cfg(unix)]
fn identity(path: &Path) -> io::Result<FileIdentity> {
    use std::os::unix::fs::MetadataExt;
    let metadata = fs::metadata(path)?;
    Ok(FileIdentity(metadata.dev(), u128::from(metadata.ino())))
}

#[cfg(windows)]
fn identity(path: &Path) -> io::Result<FileIdentity> {
    use std::os::windows::{fs::OpenOptionsExt, io::AsRawHandle};
    use windows_sys::Win32::Storage::FileSystem::{
        FILE_ID_INFO, FILE_READ_ATTRIBUTES, FileIdInfo, GetFileInformationByHandleEx,
    };

    let file = File::options()
        .access_mode(FILE_READ_ATTRIBUTES)
        .open(path)?;
    let mut info = FILE_ID_INFO::default();
    // The handle lives through the call and the buffer has the size required by FileIdInfo.
    let success = unsafe {
        GetFileInformationByHandleEx(
            file.as_raw_handle(),
            FileIdInfo,
            (&mut info as *mut FILE_ID_INFO).cast(),
            size_of::<FILE_ID_INFO>() as u32,
        )
    };
    if success == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(FileIdentity(
        info.VolumeSerialNumber,
        u128::from_ne_bytes(info.FileId.Identifier),
    ))
}

fn conflict(path: &Path, reason: &str) -> OfficeError {
    OfficeError::new("OFFICE_OUTPUT_CONFLICT", reason, true)
        .with_context("output", path.to_string_lossy().into_owned())
}

fn output_identity(path: &Path) -> Result<Option<FileIdentity>> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.is_file() => identity(path).map(Some).map_err(io_error),
        Ok(metadata) if metadata.is_symlink() => Err(conflict(
            path,
            "The output is a symbolic link. Choose another location.",
        )),
        Ok(_) => Err(io_error(io::Error::new(
            io::ErrorKind::InvalidInput,
            "The output is not a regular file.",
        ))),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(error) => Err(io_error(error)),
    }
}

pub(super) struct ProtectedInputs(HashSet<FileIdentity>);

impl ProtectedInputs {
    pub(super) fn new(paths: &[PathBuf]) -> Result<Self> {
        paths
            .iter()
            .map(|path| identity(path).map_err(io_error))
            .collect::<Result<_>>()
            .map(Self)
    }

    pub(super) fn plan(&self, path: &Path) -> Result<OutputFile> {
        let existing = output_identity(path)?;
        if existing.as_ref().is_some_and(|file| self.0.contains(file)) {
            return Err(conflict(
                path,
                "The output refers to an input file. Choose another location.",
            ));
        }
        let name = path.file_name().ok_or_else(|| {
            io_error(io::Error::new(
                io::ErrorKind::InvalidInput,
                "The output requires a file name.",
            ))
        })?;
        let parent = parent_dir(path);
        let resolved_parent = match parent.canonicalize() {
            Ok(parent) => Some(parent),
            Err(error) if error.kind() == io::ErrorKind::NotFound => None,
            Err(error) => return Err(io_error(error)),
        };
        let resolved = if let Some(parent) = &resolved_parent {
            parent.join(name)
        } else {
            std::path::absolute(path).map_err(io_error)?
        };
        Ok(OutputFile {
            path: path.to_owned(),
            existing,
            resolved_parent,
            resolved,
        })
    }
}

fn parent_dir(path: &Path) -> &Path {
    path.parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."))
}

pub(super) struct OutputFile {
    path: PathBuf,
    existing: Option<FileIdentity>,
    resolved_parent: Option<PathBuf>,
    resolved: PathBuf,
}

impl OutputFile {
    pub(super) fn ensure_distinct(&self, reserved: &Self) -> Result<()> {
        let same_existing = self.existing.is_some() && self.existing == reserved.existing;
        let same_path = if cfg!(windows) {
            self.resolved
                .to_string_lossy()
                .eq_ignore_ascii_case(&reserved.resolved.to_string_lossy())
        } else {
            self.resolved == reserved.resolved
        };
        if same_existing || same_path {
            return Err(conflict(
                &self.path,
                "Two outputs refer to the same file. Choose another location.",
            ));
        }
        Ok(())
    }

    fn verify(&self, parent: &Path) -> Result<()> {
        if parent_dir(&self.path).canonicalize().map_err(io_error)? != parent
            || output_identity(&self.path)? != self.existing
        {
            return Err(conflict(
                &self.path,
                "The output location changed before publication.",
            ));
        }
        Ok(())
    }

    pub(super) fn write(&self, render: impl FnOnce(&mut File) -> Result<()>) -> Result<()> {
        let directory = parent_dir(&self.path);
        fs::create_dir_all(directory).map_err(io_error)?;
        let parent = directory.canonicalize().map_err(io_error)?;
        if self
            .resolved_parent
            .as_ref()
            .is_some_and(|planned| *planned != parent)
        {
            return Err(conflict(
                &self.path,
                "The output directory changed before publication.",
            ));
        }
        self.verify(&parent)?;
        let (temporary, mut file) = TemporaryOutput::create(&parent).map_err(io_error)?;
        render(&mut file)?;
        file.flush().map_err(io_error)?;
        drop(file);
        self.verify(&parent)?;
        fs::rename(
            &temporary.0,
            parent.join(self.path.file_name().expect("validated file name")),
        )
        .map_err(io_error)
    }
}

struct TemporaryOutput(PathBuf);

impl TemporaryOutput {
    fn create(parent: &Path) -> io::Result<(Self, File)> {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        for _ in 0..64 {
            let serial = NEXT.fetch_add(1, Ordering::Relaxed);
            let path = parent.join(format!(".office-{}-{serial}.tmp", std::process::id()));
            match File::create_new(&path) {
                Ok(file) => return Ok((Self(path), file)),
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error),
            }
        }
        Err(io::Error::new(
            io::ErrorKind::AlreadyExists,
            "Unable to reserve an output temporary file.",
        ))
    }
}

impl Drop for TemporaryOutput {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn write_error_keeps_old_or_absent_output() {
        let root = std::env::temp_dir().join(format!("office-output-test-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let old = root.join("old.jsonl");
        let absent = root.join("absent.jsonl");
        fs::write(&old, b"original").unwrap();
        let inputs = ProtectedInputs::new(&[]).unwrap();
        for file in [&old, &absent] {
            let result = inputs.plan(file).unwrap().write(|temporary| {
                temporary.write_all(b"partial output").map_err(io_error)?;
                Err(io_error(io::Error::other("simulated write failure")))
            });
            assert_eq!(result.unwrap_err().code, "OFFICE_IO_FAILED");
        }
        assert_eq!(fs::read(&old).unwrap(), b"original");
        assert!(!absent.exists());
        assert_eq!(fs::read_dir(&root).unwrap().count(), 1);
        fs::remove_file(old).unwrap();
        fs::remove_dir(root).unwrap();
    }
}
