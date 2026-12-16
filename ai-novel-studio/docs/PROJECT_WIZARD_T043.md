# T-043 project wizard profile

`NovelService.create_project` persists optional wizard fields in a typed
`profile` object. The wizard covers genre, subtypes, tone, creative type,
pacing, viewpoint, chapter target words, language style, AI mode, POV rules,
custom requirements, update cadence and workspace ID. Existing records default
to an empty profile, so the repository migration remains backward compatible.
The raw inspiration is saved first, then the UI starts the `enrich` candidate
flow; generated settings remain candidates until the author accepts them.
The API returns the profile with the project and does not expose secrets.
