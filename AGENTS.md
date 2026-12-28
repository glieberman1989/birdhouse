# Working on Birdhouse

Read README.md and the README for the component you are changing. Check git status before editing and preserve unrelated work.

- The Raspberry Pi captures motion events and uploads them from pi/app. Keep recording independent of receiver availability. Preserve retries and checksum verification before local cleanup.
- The NAS receiver in homelab/app stores clips and serves the dashboard. Keep ingestion independent of background processing. Preserve duplicate handling, authenticated access, and human review labels.
- Use temporary media and test databases. Keep production credentials, footage, reports and database files out of Git. Never use production uploads or cleanup jobs as tests.
- Treat changes to running services, Pi hardware, TrueNAS storage and production data as separate operations requiring explicit authorization. Use TrueNAS management interfaces for deployment. Do not edit generated app files.

## Local development

On the NAS dev account, run `project birdhouse` or use `source ~/environments/birdhouse/bin/activate` in the checkout. The local Ollama helper accepts an explicit prompt via `local-ai`. Avoid including secrets or private footage.

From the repository root run the relevant tests and report any skips or missing dependencies.

```bash
python3 -m unittest discover -s pi/tests -v
(cd homelab && python -m unittest discover -s tests -v)
```

The receiver tests use FFmpeg and a temporary database. The NAS helper `bash ~/scripts/check-birdhouse.sh` also installs dependencies and runs the homelab suite. Verify the intended interpreter before installing packages. Commit and push only when requested.
