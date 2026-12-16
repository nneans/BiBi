# Shared Supabase dashboard

Requirement: Preserve the existing dashboard and base analysis, while one cloud review collection and upload history are available from multiple PCs.

Implementation: A public Sites Worker serves the existing assets and same-origin API without any ChatGPT identity or login requirement. Anonymous browser cookies scope pending uploads only. Server-only Supabase publishable key plus a narrowly scoped random RPC token authorize database functions; no server credential is shipped to the browser. Each upload is staged in bounded chunks and committed atomically. A revision cursor makes paginated reads consistent. Original base aggregates remain static and shared; new uploads are central. Public users can view and upload; clear-all is hidden in the UI and rejected by the server as explicitly selected by the user.

- [x] RED: database contract initially failed on missing bibi_status; all 8 Worker tests initially failed against the starter.
- [x] Create SQL tables/functions, verify atomic uploads, duplicate handling, consistent reads and clear; configure server secrets.
- [x] Implement Worker, cloud upload adapter, cross-PC refresh and local backup export/import. Keep the original appearance and local data available.
- [x] Browser verification with two isolated profiles against isolated bibi_test_* tables in the actual new Supabase project. All checks passed: cross-PC sharing, browser restart, duplicates, interrupted chunks invisible until commit, 500-row pagination, concurrent uploads, shared deletion, JSON backup export/import. Production data remained untouched. Read-only reviewer found no blockers. REST clear initially failed safe-update checks; explicit primary-key predicates fixed it. Automatic synchronization now skips active uploads and ignores stale revision responses.
- [x] Initially published and verified the owner-private Site, updated the Windows launcher, and provided the link.
- [ ] User-requested public revision: remove ChatGPT identity checks, allow anonymous view/upload, block global deletion, publish the verified source and switch Site access to public. Unit tests 10/10 pass and independent reviewer found no blockers.

Selected organization: flyiing-squirrel's Org (user confirmed). New project quoted at $0/month; Seoul region. DB ref: iutnumhzekhalrkuaxzo. Site ID is preserved in .openai/hosting.json.
