#!/bin/bash
# Occupation-ordered guess generator for the energies/ arm.
#
# CLAUDE.md rule D, "Natural orbitals: let the correlated density order the
# space" (ORCA manual 3.13). Not an escalation step -- it is the defensible
# INITIAL guess for every molecule in this arm, because every molecule here
# runs in an augmented basis (aug-cc-pVTZ) so that rule G's mandatory MCRPA
# Rydberg probe has diffuse functions to find. CLAUDE.md rule G states the
# consequence directly: "Energy-ordered (SCF) in an augmented basis pulls the
# diffuse manifold up to the frontier -- the window holds acceptors, no valence
# virtual." A frontier CAS(n,o) built on HF orbitals in aug-cc-pVTZ therefore
# risks taking Rydberg orbitals in place of the valence virtuals the space was
# sized for. MP2 natural orbitals are occupation-ordered, so the orbitals that
# actually correlate land at the HOMO-LUMO gap and the diffuse ones sink.
#
# Unrelaxed density is sufficient for guess orbitals (CLAUDE.md) and cheaper.
# Writes <mol>.mp2nat; feed it to CASSCF via state.moinp_override.
#
# Usage: tools/submit_mp2nat.sh <mol_id> <charge> <mult> [basis] [nprocs] [walltime] [mem]
set -e
BASE=/anvil/projects/x-phy250069/Claude/energies
mol=$1; chg=$2; mult=$3; basis=${4:-aug-cc-pVTZ}; np=${5:-16}; wt=${6:-01:00:00}; mem=${7:-72G}
d=$BASE/mp2nat/$mol
mkdir -p "$d"
cp "$BASE/molecules/$mol.xyz" "$d/"
if [ "$mult" -eq 1 ]; then hf=RHF; else hf=UHF; fi
cat > "$d/$mol.inp" <<EOF
! $hf $basis $basis/C RI-MP2 NormalPrint DEFGRID2 TightSCF SlowConv

%PAL NPROCS $np END
%maxcore 4000
%mp2
  density unrelaxed
  natorbs true
end
%SCF
  MAXITER 1000
END

* xyzfile $chg $mult $mol.xyz
EOF
cat > "$d/$mol.sbatch" <<EOF
#!/bin/bash
#SBATCH --account=phy250069
#SBATCH --partition=shared
#SBATCH --time=$wt
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=$np
#SBATCH --mem=$mem
#SBATCH --job-name=nat_$mol
#SBATCH --output=job.o%j
#SBATCH --error=job.e%j

module purge
export PATH=\$HOME/codes/openmpi416/ompi416/bin:\$PATH
export LD_LIBRARY_PATH=\$HOME/codes/openmpi416/ompi416/lib:\$LD_LIBRARY_PATH
which mpirun

/home/x-changlee/codes/orca_6_1_0_linux_x86-64_shared_openmpi418/orca $mol.inp > $mol.out
echo "\${SLURM_JOB_ID} \$? \$(date -Is)" > JOB_FINISHED
EOF
cd "$d" && sbatch "$mol.sbatch"
