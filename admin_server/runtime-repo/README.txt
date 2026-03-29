Place OpenAI-agnostic runtime ZIP bundles here and list them in manifest.json.

Each artifact:
- id: stable id used in /api/sys/download/{id} and client .runtime/{id}/
- fileName: path under this directory (no ..)
- md5: optional hex digest of the zip file; omit to skip verify
- required: if true, client preflight will download before login
- size: informational only

Example:
{
  "version": 1,
  "artifacts": [
    {
      "id": "demo-bundle",
      "fileName": "demo-bundle.zip",
      "md5": "",
      "required": false,
      "description": "Example; add your zip next to this file"
    }
  ]
}
