# Cloudflare Worker Deploy Verification

## Choose the credential route

- Confirm the exact Worker, account, domain, and intended effect before deploying. Deploy only within the scope the user explicitly approved.

- Use `muse.connector_search` to find the current Cloudflare connector doc and read it before the first change. Prefer the registered connector or secure entry form for every operation it covers.

- Never ask the user to paste a Cloudflare token in chat. Offer the secure entry route as soon as the user says a token or API key is coming.

- Leave a chat pasted token unused when the registered connector covers the named task. Never repeat or store it, and advise rotation once in plain words.

- Use a chat pasted token only when the connector cannot perform the named task and the user explicitly authorizes that one use. Keep it out of files, commands that expose it, logs, memory, and reports.

## Check the deploy before release

- Read the current Worker configuration and identify bindings, data stores, secrets, routes, and setup state that must remain unchanged. Record only nonsecret state needed for comparison.

- Confirm static paths and asset bindings are served before any auth gate. Treat a missing binding or a gate placed before CSS and JavaScript as a deploy blocker.

- Check that the release contains every file and binding the live Worker needs. Do not assume a partial upload preserves omitted assets or configuration.

- Stop before release when the target, credential route, or preserved state is unclear. Report the exact blocker and the one safe next step.

## Verify the live result

- Fetch the root page and every static file it loads without a session after deployment. Confirm each expected public asset returns success with the correct content type and does not redirect to login or return login HTML.

- Open the live page and confirm it renders styled and usable. Treat deploy success plus a successful root response as insufficient evidence.

- Compare the live version marker, file size, or hash with the staged release when one is available. Verify any changed custom domain or route at the public address the user will use.

- Recheck the nonsecret bindings, data store identity, and setup state that had to be preserved. Report any drift before calling the deploy complete.

- Test cache behavior with a create, edit, or delete action when caching changed. Confirm the next read reflects the mutation without asking the user to refresh.

- Measure performance before and after on the same endpoint when speed work shipped. Report the measured result and never promise an unverified multiplier.

## Report the result

- Report the credential route without revealing any credential value. State whether a pasted token was left unused and whether rotation was advised.

- Report each unauthenticated asset check, the rendered page check, preserved state, domain check, and cache or performance result that applied.

- Call the deploy live only after every applicable check passes. Fix and redeploy when a check fails, then repeat the full verification.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Stage the release and verify it on a preview route before production when the connector and Worker setup support one.

- Keep a nonsecret release marker in the page or status response so later deploys can prove which build is live.
