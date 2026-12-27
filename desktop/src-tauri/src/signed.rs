//! Who may tell an installed Scout something (T3.18, T3.19).
//!
//! Two public keys, one for updates and one for the remote config, so that losing
//! one does not lose the other. `docs/release/keys.md` says how they are made,
//! kept and changed. The private halves are never in this repository.

use base64::{engine::general_purpose::STANDARD, Engine};
use minisign_verify::{PublicKey, Signature};

/// What an update has to be signed with. Empty until the key exists.
pub const UPDATE_KEY: &str = include_str!("../keys/update.pub");

/// What the remote config has to be signed with. Empty until the key exists.
pub const CONFIG_KEY: &str = include_str!("../keys/config.pub");

/// Whether `signature` is this key's signature of exactly `data`.
///
/// Both come as the signing tool writes them: a minisign file in base64.
pub fn is_signed(data: &[u8], signature: &str, key: &str) -> bool {
    let read = |text: &str| {
        let bytes = STANDARD.decode(text.trim()).ok()?;
        String::from_utf8(bytes).ok()
    };
    let Some(key) = read(key).and_then(|text| PublicKey::decode(&text).ok()) else {
        return false;
    };
    let Some(signature) = read(signature).and_then(|text| Signature::decode(&text).ok()) else {
        return false;
    };
    key.verify(data, &signature, false).is_ok()
}

#[cfg(test)]
pub mod testing {
    //! Keys made for one test and thrown away with it.

    use base64::{engine::general_purpose::STANDARD, Engine};
    use minisign::KeyPair;
    use std::io::Cursor;

    pub struct Signer(KeyPair);

    impl Signer {
        pub fn new() -> Self {
            Self(KeyPair::generate_unencrypted_keypair().expect("a key"))
        }

        pub fn public(&self) -> String {
            STANDARD.encode(self.0.pk.to_box().expect("a public key").to_string())
        }

        pub fn sign(&self, data: &[u8], comment: &str) -> String {
            let signed = minisign::sign(
                Some(&self.0.pk),
                &self.0.sk,
                Cursor::new(data),
                Some(comment),
                Some("test"),
            )
            .expect("a signature");
            STANDARD.encode(signed.to_string())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{is_signed, testing::Signer};

    #[test]
    fn only_the_right_key_over_the_same_bytes_counts() {
        let ours = Signer::new();
        let signature = ours.sign(b"words", "");

        assert!(is_signed(b"words", &signature, &ours.public()));
        assert!(!is_signed(b"other words", &signature, &ours.public()));
        assert!(!is_signed(b"words", &signature, &Signer::new().public()));
    }

    #[test]
    fn with_no_key_nothing_is_signed() {
        let signature = Signer::new().sign(b"words", "");

        assert!(!is_signed(b"words", &signature, ""));
        assert!(!is_signed(b"words", "", ""));
        assert!(!is_signed(b"words", "not base64!", "nor this!"));
    }
}
