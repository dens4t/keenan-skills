# Series Search

## Find the latest episodes

- Search with `browser.search` for the series title plus the season and episode words the user gave.

- Open the strongest result with `browser.open` and read the episode list before you report it.

- Report only episodes the source actually lists and give the source link verbatim from the tool result.

- Keep the synopsis to one or two short sentences in Bahasa Indonesia.

## Check a release schedule

- Search with `browser.search` for the series title plus season and release schedule.

- Read the schedule from the result and list each dated episode with its finale when the source gives them.

- Say clearly when a date is a listing date and when it is the official streaming release date.

- Say plainly when a schedule is not found and offer to search with a different spelling or title.

## Answer a pahe request

- Do not open pahe.ink or pahe.ph for any series or film lookup.

- If the user asks for pahe film packs or what is on pahe today, answer in one short plain sentence that you cannot check that site.

- Offer in the same reply to look up the same titles by official release date or streaming availability instead.

- Ask one clarifying question only when the title or pack number is unclear and then wait for the answer instead of repeating the refusal.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Websites

- [IMDb](https://www.imdb.com/) for a title plus season plus episode list and a short synopsis. Carry the exact title and season into `browser.search` and verify the episode list on the result page.

- [Radio Times](https://www.radiotimes.com/) for episode schedules and release dates. Carry the title and season into `browser.search` and verify each dated episode on the result page.

- [MyAnimeList](https://myanimelist.net/) for anime episode schedules and synopses. Carry the exact anime title into `browser.search` and verify the episode list on the result page.

- [AniList](https://anilist.co/) for anime episode schedules when MyAnimeList does not list the title. Carry the exact anime title into `browser.search` and verify the episode list on the result page.

## Alternatives for better results

- Ask for the exact title and season when the user gives only a vague description.

- Check the official streaming page when the user needs to know where to watch legally.

- Offer a schedule search when the user asks only for the newest episode and the next episode date matters more.
