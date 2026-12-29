# Script Meta

This page provides a walkthrough of the `meta.yaml` file.

## Important Keys and Data Types

- **alias** (`string`)  
  Alias of the script, which can be used instead of tags when running a script.

- **uid** (`string`)  
  Unique identifier for individual scripts. Can be used instead of tags when running a script.

- **automation_alias** (`string`)  
  Alias specific to script automation.

- **automation_uid** (`string`)  
  Unique identifier for script automation.

- **category** (`string`)  
  Defines the script category.

- **tags** (`list of strings`)  
  List of tags users can specify to run the script.

- **default_env** (`dictionary` with `string` values)  
  Contains key-value pairs representing environment variables and their default values for a script. These default values are overridden if the same environment variable is set in script files or inherited from a parent script.

- **env** (`dictionary` with `string` values)  
  Defines environment variables and their corresponding values.

- **input_mapping** (`dictionary` with `string` values)  
  Maps input flags related to a script to corresponding environment variables. Only keys specified under `input_mapping` in `meta.yaml` are mapped to environment variables.

- **env_key_mapping** (`dictionary` with `string` values)  
  Maps one environment key to another just for the `run` script execution.

- **new_env_keys** (`list of strings`)  
  Specifies environment keys that should be passed to a parent script if this script is used as a dependency.

- **new_state_keys** (`list of strings`)  
  Specifies state keys that should be passed to a parent script when used as a dependency.

- **cache_lock_timeout** (`integer` or `string`, default `300`)  
  How long to wait when another `mlc` process is already creating the same cache entry, in seconds or with a unit (`90s`, `10m`, `2h`, `1d`). The finished entry is then reused. If the time runs out, a separate cache entry is created. Set it above the usual build time for slow scripts; `0` does not wait. Runs with `--renew` wait for each other in the same way, while `--new` never waits. Can also be set in a variation.

- **tmp_cache_expiration** (`integer` or `string`, default `1h`, or `cache_lock_timeout` if that is longer)  
  If another process is creating the same cache entry but has not changed any file in its cache folder, or in those of the dependencies it is building, for this long, it is assumed to be hung: new runs do not wait for it and create a separate cache entry. Raise it for scripts that work for long without writing there. Same format as `cache_lock_timeout`, and can also be set in a variation. Entries left by failed or killed runs never cause a wait.

- **add_deps_recursive** (`dictionary`)  
  Customizes recursive dependencies with nested `tags` and other attributes.

---

## Dependencies  

Dependencies in a script are specified as a **list of dictionaries**. Each dictionary can contain:

- **tags**  
  Comma-separated list of tags to identify a dependent script.

- **names** (`list of strings`)  
  Identifiers for dependencies, allowing users to modify the dependency execution when needed.

- **enable_if_env** (`dictionary` with `list of strings` values)  
  Specifies conditions under which a dependency is enabled based on environment variables. The conditions are **ANDed**.

- **enable_if_any_env** (`dictionary` with `list of strings` values)  
  Specifies conditions under which a dependency is enabled based on environment variables. The conditions are **ORed**.

- **skip_if_env** (`dictionary` with `list of strings` values)  
  Specifies conditions under which a dependency should be skipped. The conditions are **ANDed**.

- **skip_if_any_env** (`dictionary` with `list of strings` values)  
  Specifies conditions under which a dependency should be skipped. The conditions are **ORed**.

Any other script meta keys can also be included, which will be passed to the dependent script.

### Dependency Actions

By default a dependency is executed with the `run` action. The `action` key launches it with another script action instead, and the option blocks customize that action.

```yaml
deps:
  - tags: run,my-benchmark
    names:
      - my-benchmark
    action: slurm-docker
    env:
      MLC_MODEL_NAME: <<<MLC_MODEL_NAME>>>
    slurm:
      partition: <<<MLC_SLURM_PARTITION>>>
      nodes: 1
    docker:
      os: ubuntu
      os_version: "24.04"
```

- **action** (`string`)  
  One of `run`, `docker-run`, `apptainer-run`, `experiment-run`, `slurm-run`, `slurm-docker`, `slurm-apptainer`, `slurm-experiment`, `remote-run`, `remote-docker`, `remote-experiment`, `remote-slurm`, `remote-slurm-docker`, `remote-slurm-apptainer`, `remote-slurm-experiment`.

- **docker**, **apptainer**, **slurm**, **remote**, **experiment** (`dictionary`)  
  Options for the action. Each key maps to the command line option with the matching prefix, e.g. `slurm: {partition: gpu}` is `--slurm_partition=gpu` (`experiment` maps to `--exp_*`). Blocks not used by the selected action are ignored.

- **exp** (`dictionary`)  
  Inputs to sweep in the experiment actions, e.g. `exp: {threads: [1, 2, 4]}` is `--exp.threads,=1,2,4`.

- **skip_reindex** (`boolean`, default `false`)  
  After a non-`run` dependency the MLC index is re-read, so that caches it added to the shared MLC repos can be reused by the rest of the script. Set to `true` to skip this, e.g. when the dependency does not write to the shared cache or the cache is very large. Skipped entries are picked up by the next `mlc` command.

`<<<KEY>>>` placeholders are resolved from the env of the parent script; options whose `KEY` is not set are omitted. Everything can be overridden from the command line, e.g. `--adr.my-benchmark.action=docker-run --adr.my-benchmark.docker.os=rhel`.

Differences from a `run` dependency:

- `env` and `state` set by the dependent script are **not** returned to the parent script.
- `experiment-run` receives the full env of the parent script. All other actions receive only the `env` of the dependency entry and the parent keys matched by its `force_env_keys`.
- `--fake_run` still launches the dependency; use `skip_if_fake_run: true` to avoid it.

### Types of Dependencies  

In MLC scripts, there are **four types of dependencies**:

1. **deps**  
   Executes **after** processing the script meta, but **before** the `preprocess` function.

2. **prehook_deps**  
   Executes **after** the `preprocess` function, but **before** the `run` script.

3. **posthook_deps**  
   Executes **after** the `run` script, but **before** the `postprocess` function.

4. **post_deps**  
   Executes **after** the `postprocess` function.

For more details on script execution flow, see [Script Execution Flow](execution-flow.md).

---

## Variation Configuration  

- **variations** (`dictionary`)  
  Contains script variations, including attributes like `alias`, `default_variations`, and `group`.

- **group** (`string`)  
  Specifies the script variation group.  
  
    - A maximum of **one variation** from a given group can be selected during script invocation.  
    - If `default: true` is set for a variation in a group, that variation is turned **on by default**, unless another variation is specified during script invocation.

- **default_variations** (`dictionary` with `string` values)  
  Specifies default variations for the script.

---

## Docker Configuration  

The `docker` key contains Docker-specific configurations:

- **base_image** (`string`)  
  Base Docker image.

- **image_name** (`string`)  
  Docker image name.

- **os** (`string`)  
  Operating system.

- **os_version** (`string`)  
  OS version.

- **deps** (`list of dictionaries`)  
  Specifies dependencies required in Docker.

- **env** (`dictionary` with `string` values)  
  Defines environment variables inside the container.

- **interactive** (`boolean`)  
  Indicates if the container should be interactive.

- **extra_run_args** (`string`)  
  Additional arguments for `docker run`.

- **mounts** (`list of strings`)  
  Specifies mount paths in the format `"source:destination"`.

- **pre_run_cmds** (`list of strings`)  
  Commands to execute **before** starting the container.

- **docker_input_mapping** (`dictionary` with `string` values)  
  Maps input parameters to Docker environment variables.

- **use_host_user_id** (`boolean`)  
  Uses the host's user ID inside the container.

- **use_host_group_id** (`boolean`)  
  Uses the host's group ID inside the container.

- **skip_run_cmd** (`string`)  
  Command to **skip execution**.

- **shm_size** (`string`)  
  Defines shared memory size.

- **real_run** (`boolean`)  

    - `true`: The container **runs the MLC script**.  
    - `false`: Only the dependencies are executed.

- **all_gpus** (`string`)  
  Use all available GPUs.

---

