# House rules for every build
Put the result in the folder `result/`:
- `make.py`: the program. `python3 result/make.py --data <data folder> --out <folder>` writes `index.html` and `facts.json`. It will also be run later on another data folder of the same form, with other months and categories, without you. So nothing from the data may be typed into the program.
- Use only Python's standard library. No internet, at build time or in the page. The same data always gives the same result.
- `index.html`: one page in simple English that opens with a double click on a computer or a phone. Charts are fine, but every important number must also stand as text in the page itself, not only in a script or a picture. Write numbers like 12,345.60. State your assumptions briefly on the page.
- `facts.json`: a list with every number shown that has a name in the data guide: `{"measure": "spent", "period": "2026-05", "group": "food", "value": 1234.56}`. Use exactly those names, and `all` where the guide says so. Do not round more than two decimals.
- The page must not say who worked on it or who gave advice.
You have 30 minutes. Work only inside this folder.
