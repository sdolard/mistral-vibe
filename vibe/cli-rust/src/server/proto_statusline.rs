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
    pub truncated: bool,
    pub busy: bool,
}
