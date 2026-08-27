# Troubleshooting

- **Invalid or expired Cookie:** paste a current Cookie value and validate it again. Cookie names are only required for optional additional cookies.
- **Preview is not ready:** resolve any `REVIEW` rows in the local catalogue evidence before collection can start.
- **Output directory rejected:** choose a writable external directory outside the repository and protected workspaces.
- **Network interruption:** pause or allow the run to settle, then resume. Retry limits prevent infinite loops.
- **Application restarted mid-run:** use **Find Existing Runs**, select the same run, authenticate, and resume. Valid files are revalidated rather than downloaded again.
- **Disk/write failure:** free space or correct permissions, then resume or rebuild. Atomic writes prevent partial metadata from being presented as valid.
- **Question Bank not built:** select a collection containing a complete inventory and choose **Build Question Bank**.
- **Question Bank invalid:** rebuild from the complete inventory. A failed rebuild preserves the prior valid index where one exists.
- **Review required:** open the review queue to inspect known evidence and reason codes; unresolved items are not guessed.
- **PDF unavailable:** confirm the indexed physical file still exists beneath the selected collection root. Outside-root files are deliberately blocked.
