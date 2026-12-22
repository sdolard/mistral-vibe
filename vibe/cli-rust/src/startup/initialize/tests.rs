//! Peer capabilities stay limited to private interactive CLI connections.

use super::offers_session_peers;
use crate::shared_server::ConnectionEnvironment;

#[test]
fn peer_capability_requires_a_private_cli_connection() {
    let shared = ConnectionEnvironment::default();
    assert!(offers_session_peers(None, "cli"));
    assert!(!offers_session_peers(Some(&shared), "cli"));
    assert!(!offers_session_peers(None, "acp"));
    assert!(!offers_session_peers(None, "programmatic"));
}
