# Local rollback

Checkpoint: `implementation/final/checkpoint/flowpay-before-final.zip` with SHA-256 inventory `checkpoint/hashes.json`. It preserves the authoritative local Tasks 1–3 source and is excluded from the shareable package.

Stop only your frontend process and preserve any later work. Extract into a separate workspace directory. Restore only `changed_existing` files from `source-verification.json`; then remove the four `new_source` files only after restoring their callers and if no later work depends on them. Do not mirror/delete the project, restore old GitHub source, reset the database or overwrite `.env`, `.local`, backend/simulator state, existing audits or user documents. Hard-refresh after restarting Node. Keep unresolved purchase recovery records; do not clear browser storage to make another purchase. No Git operation or database action is required.
