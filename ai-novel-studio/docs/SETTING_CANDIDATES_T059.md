# T-059 candidate setting approval

`setting_candidates.py` keeps extracted settings in a pending inbox. A
candidate carries its source excerpt and cannot modify the StoryBible until an
explicit reviewer decision marks it approved; rejection remains non-mutating.
Applying an approved candidate still passes through the StoryBible validator.

This is the approval boundary only. It does not claim automated extraction,
human review volume or authorization of any real user material.
