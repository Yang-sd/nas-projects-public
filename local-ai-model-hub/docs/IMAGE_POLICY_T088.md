# T-088 image safety and privacy policy

Date: 2026-08-22

`decide_image_policy` fails closed when NSFW score is missing, blocks scores at
or above 0.8, requires consent evidence for real people and requires a watermark
for private-source outputs. It returns reasons and a watermark decision for
auditing; it does not claim an NSFW classifier is installed.
