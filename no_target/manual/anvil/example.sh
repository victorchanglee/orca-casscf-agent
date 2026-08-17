#!/bin/bash
#SBATCH -A phy250069
#SBATCH --nodes=1             # Total # of nodes 
#SBATCH --ntasks-per-node=32   # Total # of MPI tasks per node
#SBATCH --time=24:00:00        # Total run time limit (hh:mm:ss)
#SBATCH -J orca          # Job name
#SBATCH -o job.o%j          # Name of stdout output file
#SBATCH -e job.e%j          # Name of stderr error file
#SBATCH -p shared          # Queue (partition) name

# Manage processing environment, load compilers and applications.

module purge

export PATH=$HOME/codes/openmpi416/ompi416/bin:$PATH
export LD_LIBRARY_PATH=$HOME/codes/openmpi416/ompi416/lib:$LD_LIBRARY_PATH

# Verify which mpirun is being used
which mpirun


/home/x-changlee/codes/orca_6_1_0_linux_x86-64_shared_openmpi418/orca orca.in > orca.out
