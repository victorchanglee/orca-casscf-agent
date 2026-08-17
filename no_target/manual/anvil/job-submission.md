# Anvil job submission (SLURM)

Reference notes on submitting jobs on Purdue RCAC's Anvil cluster, the
machine this project runs on. Compiled from the RCAC Anvil user guide:
<https://docs.rcac.purdue.edu/userguides/anvil/jobs/> (fetched 2026-08-03).

Replaces the previous `Job Submission - RCAC Documentation.pdf`, which was
corrupted (missing xref table/trailer — likely an incomplete save) and
unreadable by any local tool (`pdftotext`, `ghostscript`).

## Core commands

| Command | Purpose |
| --- | --- |
| `sbatch` | Submit a batch job |
| `squeue -u $USER` | Check queue status |
| `scontrol show job <jobid>` | Detailed job info |
| `scancel <jobid>` / `scancel -u $USER` | Cancel one job / all your jobs |
| `sinteractive` | Request an interactive shell on compute nodes |
| `scontrol hold job <jobid>` / `release job <jobid>` | Hold / release a queued job |
| `wait_time -j <jobid>` | Predicted wait time |
| `jobinfo <jobid>` | Query a completed job's details |
| `jobscript <jobid>` | Show the script a job was submitted with |
| `showpartitions` | List partitions and current usage |
| `sfeatures` | List node constraint features |
| `mybalance` | Check allocation SU balance |

## Partitions

| Partition | Node type | Max nodes | Max cores | Max walltime | Charge |
| --- | --- | --- | --- | --- | --- |
| `debug` | regular | 2 | 256 | 2 h | 1x |
| `gpu-debug` | GPU | 1 | 2 GPUs | 0.5 h | 1x |
| `wholenode` | regular | 16 | 2,048 | 96 h | 1x, node-exclusive |
| `wide` | regular | 56 | 7,168 | 12 h | 1x, node-exclusive |
| `shared` | regular | 1 | 128 | 96 h | 1x |
| `highmem` | large-memory | 1 | 128 | 48 h | 4x |
| `gpu` | GPU | — | — | 48 h | 1x |
| `ai` | AI | — | — | 48 h | 1x |

- Default partition is `shared` if `-p` is omitted.
- GPU/AI: max 12 GPUs per user, 32 per allocation.
- `wholenode`/`wide` charge for all 128 cores per node regardless of how
  many are actually requested (node-exclusive).
- `shared` charges by cores requested or fractional memory, whichever is
  larger.
- `highmem` charges 4 SU/core.
- GPU jobs: 1 SU ≈ one GPU with ≤120GB memory for one hour.
- Max single job size is 7,168 cores (`wide`); contact support for larger.
- Running jobs on login nodes violates Anvil policy — always use `sbatch`/
  `sinteractive`.

## Required `#SBATCH` directives

```bash
#SBATCH -A <account>          # allocation account (required)
#SBATCH -p <partition>        # partition name (required)
#SBATCH --nodes=N
#SBATCH --ntasks=N
#SBATCH --cpus-per-task=N
#SBATCH --mem=XG
#SBATCH --job-name NAME
#SBATCH -t HH:MM:SS
#SBATCH --output=PATH
#SBATCH --error=PATH
#SBATCH --gpus-per-node=N     # GPU jobs only
```

Defaults if unspecified: 1 node, 30 minutes walltime.

## Examples

```bash
# basic batch submission
sbatch --nodes=1 --ntasks=1 -t 1:30:00 myjobfile

# multi-node MPI job
sbatch --nodes=2 --ntasks=256 myjobfile

# interactive job
sinteractive -p wholenode -N 2 -n 256 -A allocation_name
# exit with `exit` or Ctrl-D
```

## Job dependencies

```bash
--dependency=after:jobid                     # start after job begins
--dependency=afterok:jobid                   # start after successful completion
--dependency=afternotok:jobid                # start if previous job failed
--dependency=afterany:jobid                  # start regardless of outcome
--dependency=after:job1:job2,afterok:job3    # combine conditions
```

## Environment variables in a job script

`$SLURM_SUBMIT_DIR`, `$SLURM_JOBID`, `$SLURM_JOB_NAME`,
`$SLURM_JOB_NODELIST`, `$SLURM_NTASKS`, `$SLURM_JOB_PARTITION`.

## Modules

`module load <software>`, `module purge`.
