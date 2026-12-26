use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StatusLineRenderParams {
    pub session_id: String,
    pub request_id: String,
}

#[derive(Debug, Clone, Default, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct StatusLineRenderResponse {
    pub request_id: String,
    pub lines: Vec<String>,
    /// Raw JSON on purpose: any shape must never fail the whole response
    /// (ADR 0014); `status_line::segments` parses it tolerantly.
    pub segments: Option<serde_json::Value>,
    pub truncated: bool,
    pub busy: bool,
}
