# Bagi Nominal

## Split the total

- Take the nominal from a command such as /bagi 840.000 or bagi 5.640.000 and strip dots, commas and the Rp mark before you use it.

- Run the script at ~/workspace/custom-skills/local-bagi-nominal/bin/bagi.py with python3 and the cleaned nominal as the argument.

- Check the script output before you show it. The parts must add up to the exact total, each part must stay under Rp500.000, each part must be a multiple of 100, and no two parts next to each other may be equal.

- Keep the part count at the smallest count that works, which is the total divided by 499.999 and rounded up, unless the wider spread rule below applies.

## Use a wider spread when the average nears the ceiling

- Work out the smallest count first and divide the total by that count to get the average part.

- When the average is above Rp450.000, the smallest count forces every part into a narrow band near the Rp500.000 ceiling, so do not use the smallest count by default. (Sejak 25 Nov 2026 skrip `bagi.py` sudah melakukannya otomatis: jumlah bagian ditambah ~1,5x sampai rata-rata ≤ Rp450.000, dan pemilihan nilai dibatasi supaya tidak menggantung — perbaikan atas kasus Rp6.480.000 yang macet 24 Nov 2026.)

- Ask how many parts the user wants or offer a wider spread with more parts, for example about one and a half times the smallest count rounded up, with parts spread well below the ceiling.

- When the user already asked for a random split or a wider spread, use more parts without asking again.

- Keep every other check in place. The parts must add up to the exact total, each part must stay under Rp500.000, each part must be a multiple of 100, and no two parts next to each other may be equal.

- When the script fails after 200 tries even though the total is a multiple of 100, split by hand with more parts and a wider spread instead of stopping. Say in plain words that the script could not find a split and that you used a wider split.

## Handle a total that is not a multiple of 100

- Read the remainder first. When the total is not a multiple of 100 the script fails after 200 tries because its last part can never be a multiple of 100.

- Split by hand in that case. Make every part except the last a multiple of 100 under Rp500.000 with no two parts next to each other equal, then let the last part take the remainder so the parts still add up to the exact total.

- Say the exception in plain words next to the result. Name the last part and the remainder it carries so the user sees the multiple of 100 rule was bent only there.

- Keep the other rules in place. Every part still stays under Rp500.000 and no two parts next to each other are equal.

- Return a total under Rp500.000 as one part unchanged. The script already does this and the remainder rule never applies to it.

## Present the result

- Show the parts as a numbered list in Bahasa Indonesia with the total on its own line and a check mark when the total matches exactly.

- Show the exception line right under the list when the last part carries a remainder.

- Say in one short line when you used a wider spread instead of the smallest count.

## Available connectors

- Use muse.connector_search to find other connectors and muse.skill_search to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with Custom Connectors and MCPs, or build a custom connector.

## Alternatives for better results

- Offer to round the total to the nearest 100 before you split when the user says the small remainder does not matter. A rounded total keeps every part a multiple of 100.

- Ask how many parts the user wants when the count matters to them. More parts make each part smaller and the split still follows the same rules.
