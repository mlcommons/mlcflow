import re
from .action import Action
import os
import sys
import importlib
import json
import inspect
from . import utils
from .error_codes import get_error_guidance
from .logger import logger


class ScriptAction(Action):
    """
    ####################################################################################################################
    Script Action
    ####################################################################################################################

    The following actions are currently supported for scripts:
    1.  Add
    2.  Find
    3.  Show
    4.  Move(mv)
    5.  Remove(rm)
    6.  Copy(cp)
    7.  Run
    8.  Docker
    9.  Apptainer
    10. Test
    11. Experiment

    Scripts in MLCFlow can be identified using different methods:

    Using tags: --tags=<comma-separated-tags> (e.g., --tags=detect,os)
    Using alias: <script_alias> (e.g., detect-os)
    Using UID: <script_uid> (e.g., 5b4e0237da074764)
    Using both alias and UID: <script_alias>,<script_uid> (e.g., detect-os,5b4e0237da074764)

    """

    # Docstrings shown by `--help` for each action; composite actions also
    # show the help of the actions they wrap.
    HELP_COMPONENTS = {
        'run': ['run'],
        'docker': ['docker_run', 'run'],
        'docker_run': ['docker_run', 'run'],
        'apptainer': ['apptainer_run', 'run'],
        'apptainer_run': ['apptainer_run', 'run'],
        'experiment': ['experiment', 'run'],
        'remote_run': ['remote_run', 'run'],
        'remote_docker': ['remote_docker', 'remote_run', 'docker_run', 'run'],
        'remote_experiment': ['remote_experiment', 'remote_run',
                              'experiment', 'run'],
        'slurm_run': ['slurm_run', 'run'],
        'slurm_docker': ['slurm_docker', 'slurm_run', 'docker_run', 'run'],
        'slurm_apptainer': ['slurm_apptainer', 'slurm_run', 'apptainer_run',
                            'run'],
        'slurm_experiment': ['slurm_experiment', 'slurm_run', 'experiment',
                             'run'],
        'remote_slurm': ['remote_slurm', 'remote_run', 'slurm_run', 'run'],
        'remote_slurm_experiment': ['remote_slurm_experiment', 'remote_run',
                                    'slurm_run', 'experiment', 'run'],
        'remote_slurm_docker': ['remote_slurm_docker', 'remote_run',
                                'slurm_run', 'docker_run', 'run'],
        'remote_slurm_apptainer': ['remote_slurm_apptainer', 'remote_run',
                                   'slurm_run', 'apptainer_run', 'run'],
    }

    parent = None

    def __init__(self, parent=None):
        self.parent = parent
        self.__dict__.update(vars(parent))

    def search(self, i):
        """
    ####################################################################################################################
    Target: Script
    Action: Find (Alias: Search)
    ####################################################################################################################

    The `find` (or `search`) action retrieves the path of scripts available in MLC repositories.

    Example Command:

    mlc find script --tags=detect,os -f

        """
        if not i.get('target_name'):
            i['target_name'] = "script"
        res = self.parent.search(i)
        return res

    find = search

    def rm(self, i):
        """
    ####################################################################################################################
    Target: Script
    Action: Remove(rm)
    ####################################################################################################################

    The `remove` (`rm`) action deletes one or more scripts from MLC repositories.

    Example Command:

    mlc rm script --tags=detect,os -f

        """
        if not i.get('target_name'):
            i['target_name'] = "script"
        logger.debug(f"Removing script with input: {i}")
        return self.parent.rm(i)

    def show(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: Show
    ####################################################################################################################

    The `show` action retrieves the path and metadata of the searched script in MLC repositories.

    Example Command:

    mlc show script --tags=detect,os

    Example Output:

      arjun@intel-spr-i9:~$ mlc show script --tags=detect,os
      [2025-02-14 02:56:16,604 main.py:1404 INFO] - Showing script with tags: detect,os
      Location: /home/arjun/MLC/repos/gateoverflow@mlperf-automations/script/detect-os:
      Main Script Meta:
        uid: 863735b7db8c44fc
        alias: detect-os
        description: Detects the operating system and platform information
        tags: ['detect-os', 'detect', 'os', 'info']
        new_env_keys: ['MLC_HOST_OS_*', '+MLC_HOST_OS_*', 'MLC_HOST_PLATFORM_*', 'MLC_HOST_PYTHON_*', 'MLC_HOST_SYSTEM_NAME',
                       'MLC_RUN_STATE_DOCKER', '+PATH']
        new_state_keys: ['os_uname_*']
      ......................................................
      For full script meta, see meta file at /home/arjun/MLC/repos/gateoverflow@mlperf-automations/script/detect-os/meta.yaml

    Note:
    - The `find` action is a subset of `show`, retrieving only the path of the searched script in MLC repositories.

        """
        self.action_type = "script"
        res = self.search(run_args)
        if res['return'] > 0:
            return res
        logger.info(f"Showing script with tags: {run_args.get('tags')}")
        script_meta_keys_to_show = [
            "uid",
            "alias",
            "description",
            "tags",
            "new_env_keys",
            "new_state_keys",
            "cache"]
        for item in res['list']:
            print(f"""Location: {item.path}:
Main Script Meta:""")
            for key in script_meta_keys_to_show:
                if key in item.meta:
                    print(f"""    {key}: {item.meta[key]}""")
            if "input_mapping" in item.meta:
                print("    Input mapping:")
                utils.printd(item.meta["input_mapping"], begin_spaces=8)
            print("......................................................")
            print(
                f"""For full script meta, see meta file at {os.path.join(item.path, "meta.yaml")}""")
            print("")

        return {'return': 0}

    def add(self, i):
        """
    ####################################################################################################################
    Target: Script
    Action: Add
    ####################################################################################################################

    The `add` action creates a new script in a registered MLC repository.

    Syntax:

    mlc add script <user@repo>:new_script --tags=benchmark

    Options:
        --template_tags: A comma-separated list of tags to create a new MLC script based on existing templates.

    Example Output:

      arjun@intel-spr-i9:~$ mlc add script gateoverflow@mlperf-automations --tags=benchmark --template_tags=app,mlperf,inference
      More than one script found for None:
      1. /home/arjun/MLC/repos/gateoverflow@mlperf-automations/script/app-mlperf-inference-mlcommons-python
      2. /home/arjun/MLC/repos/gateoverflow@mlperf-automations/script/app-mlperf-inference-ctuning-cpp-tflite
      3. /home/arjun/MLC/repos/gateoverflow@mlperf-automations/script/app-mlperf-inference
      4. /home/arjun/MLC/repos/gateoverflow@mlperf-automations/script/app-mlperf-inference-mlcommons-cpp
      Select the correct one (enter number, default=1): 1
      [2025-02-14 02:58:33,453 main.py:664 INFO] - Folder successfully copied from /home/arjun/MLC/repos/
        gateoverflow@mlperf-automations/script/app-mlperf-inference-mlcommons-python to /home/arjun/MLC/repos/
        gateoverflow@mlperf-automations/script/gateoverflow@mlperf-automations

        """
        # """
        # Adds a new script to the repository.

        # Args:
        #     i (dict): Input dictionary with the following keys:
        #         - item_repo (tuple): Repository alias and UID (default: local repo).
        #         - item (str): Item alias and optional UID in "alias,uid" format.
        #         - tags (str): Comma-separated tags.
        #         - yaml (bool): Whether to save metadata in YAML format. Defaults to JSON.

        # Returns:
        #     dict: Result of the operation with 'return' code and error/message if applicable.
        # """
        # Determine repository
        if i.get('details'):
            item = i['details']
        else:
            item = i.get('item')
        if not item:
            return {'return': 1, 'error': f"""No script item given to add. Please use mlc add script <repo_name>:<script_name> --tags=<script_tags> format to add a script to a given repo"""}
        ii = {}
        ii['target'] = "script"
        ii['src_tags'] = i.get("template_tags", "template,generic")
        ii['dest'] = item
        ii['tags'] = i.get('tags', [])
        res = self.cp(ii)

        return res

    def dynamic_import_module(self, script_path):
        # Validate the script_path
        if not os.path.exists(script_path):
            raise FileNotFoundError(f"Script file not found: {script_path}")

        # Add the parent folder of the script to sys.path
        script_dir = os.path.dirname(script_path)
        automation_dir = os.path.dirname(script_dir)  # automation folder

        if automation_dir not in sys.path:
            sys.path.insert(0, automation_dir)

        # Dynamically load the module
        module_name = os.path.splitext(os.path.basename(script_path))[0]
        spec = importlib.util.spec_from_file_location(module_name, script_path)
        if spec is None or spec.loader is None:
            raise ImportError(
                f"Cannot create a module spec for: {script_path}")

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        return module

    def _content_repo_registered(self):
        # automation/ ships bundled with mlcflow, so find_target_folder()
        # always succeeds regardless of whether any script *content* repo
        # (mlcommons@mlperf-automations or a fork/custom clone of it) is
        # registered. "engine missing" is no longer a reliable signal that
        # content needs pulling. Don't hardcode a specific repo alias here —
        # forks (e.g. gateoverflow@mlperf-automations) are valid too — check
        # generically for any repo with actual script content instead, same
        # as find_target_folder() does for the (now-bundled) automation/
        # folder, just one level up at <repo>/script/ instead of
        # <repo>/automation/script/.
        for repo in self.repos:
            script_dir = os.path.join(repo.path, 'script')
            if os.path.isdir(script_dir) and os.listdir(script_dir):
                return True
        return False

    def call_script_module_function(self, function_name, run_args):
        self.action_type = "script"
        repos_folder = self.repos_path

        # Import script submodule
        script_path = self.find_target_folder("script")
        if not script_path or not self._content_repo_registered():
            logger.warning(
                "Script automation not found. Automatically pulling mlcommons@mlperf-automations repository..."
                if not script_path else
                "No script content repo registered. Automatically pulling mlcommons@mlperf-automations...")

            # Use the access method to pull the required repository
            result = self.access({
                "automation": "repo",
                "action": "pull",
                "repo": "mlcommons@mlperf-automations",
                "branch": "main",
                "fast_forward_only": True
            })

            if result['return'] == 0:
                # Actions copy repos from the parent, and an index built from an
                # outdated list drops the pulled repo as deleted
                for action in (self.parent, self):
                    action.repos = self.load_repos_and_meta()
                    action._index = None

                # Try to find the script path again after pulling
                script_path = self.find_target_folder("script")
                if not script_path or not self._content_repo_registered():
                    return {
                        'return': 1, 'error': f"""Script automation still not found after pulling mlcommons@mlperf-automations --branch=main."""}
            else:
                # If pull failed, return the original error with additional
                # info
                logger.error(
                    f"Failed to pull mlcommons@mlperf-automations repository: {result.get('error', 'Unknown error')}")
                return {
                    'return': 1, 'error': f"""Script automation not found and failed to automatically pull mlcommons@mlperf-automations --branch=main. Please run "mlc pull repo mlcommons@mlperf-automations --branch=main" manually: {result.get('error', 'Unknown error')}"""}

        module_path = os.path.join(script_path, "module.py")
        module = self.dynamic_import_module(module_path)

        # Check if ScriptAutomation is defined in the module
        if hasattr(module, 'ScriptAutomation'):
            ctor = module.ScriptAutomation.__init__
            params = inspect.signature(ctor).parameters

            if 'run_args' in params:
                automation_instance = module.ScriptAutomation(
                    self, module_path, run_args)
            else:
                automation_instance = module.ScriptAutomation(
                    self, module_path)

            try:
                method = getattr(automation_instance, function_name, None)
                if method is None:
                    return {
                        'return': 1,
                        'error': (
                            f"Action '{function_name}' is not supported by the loaded "
                            f"automation engine at '{module_path}'. "
                            "You may need a newer version of mlcflow."
                        )
                    }
                result = method(run_args)
            except ScriptExecutionError:
                raise
            except Exception as exc:
                _repo_match = re.search(r'/repos/([^/]+)/', module_path)
                _repo_alias = _repo_match.group(1) if _repo_match else None
                _script_name = run_args.get('tags', run_args.get('details'))
                raise ScriptExecutionError(
                    f"Script {function_name} execution failed in {module_path}." +
                    "\nError : " + f"{type(exc).__name__}: {exc}",
                    script_name=_script_name, repo_alias=_repo_alias, module_path=module_path,
                    run_args=run_args) from exc

            if result['return'] > 0:
                error = result.get('error', "")
                error_guidance = get_error_guidance(
                    result.get('error_code', result.get('return')), error)
                _name_match = re.search(r'name\s*=\s*([^,)]+)', error)
                _script_name = _name_match.group(1).strip() if _name_match else run_args.get(
                    'tags', run_args.get('details'))
                _repo_match = re.search(r'/repos/([^/]+)/', module_path)
                _repo_alias = _repo_match.group(1) if _repo_match else None
                # Dump dependency version info to file for debugging
                _version_info_file = None
                _version_info = result.get('version_info', [])
                if _version_info:
                    _version_info_file = os.path.join(
                        os.getcwd(), 'mlc-error-version-info.json')
                    try:
                        with open(_version_info_file, 'w') as _vf:
                            json.dump(_version_info, _vf, indent=2)
                    except Exception:
                        _version_info_file = None
                raise ScriptExecutionError(
                    f"Script {function_name} execution failed in {module_path}. \nError : {error}",
                    script_name=_script_name, repo_alias=_repo_alias, module_path=module_path,
                    run_args=run_args, version_info_file=_version_info_file,
                    error_code=error_guidance.get(
                        'error_code') if error_guidance else None,
                    error_guidance=error_guidance)

            if str(run_args.get("mlc_output")).lower() in [
                    "on", "true", "yes", "1"]:
                with open("tmp-state.json", "w") as f:
                    json.dump(result['new_state'], f, indent=2)

                with open("tmp-run-env.out", "w") as f:
                    for key, val in (result.get('new_env') or {}).items():
                        f.write(f"""{key}="{val}"\n""")

            return result
        else:
            logger.info("ScriptAutomation class not found in the script.")
            return {'return': 1,
                    'error': 'ScriptAutomation class not found in the script.'}

    def docker(self, run_args):
        return self.docker_run(run_args)

    def docker_run(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: Docker
    ####################################################################################################################

    The `docker` action runs scripts inside a containerized environment.

    An MLCFlow script can be executed inside a Docker container using either of the following syntaxes:

    1. Docker Run: mlc docker run --tags=<script tags> <run flags> (e.g., mlc docker run --tags=detect,os --docker_dt
                       --docker_cache=no)
    2. Docker Script: mlc docker script --tags=<script tags> <run flags> (e.g., mlc docker script --tags=detect,os
                          --docker_dt --docker_cache=no)

    Flags Available:

    Image build / Dockerfile options:
    1. --docker_base_image:
        Base image to build the Docker image from.
    2. --docker_os:
        Operating system for the generated Dockerfile (default: ubuntu).
    3. --docker_os_version:
        OS version for the generated Dockerfile.
    4. --docker_image_name:
        Explicit name for the built Docker image.
    5. --docker_image_repo:
        Custom Docker image repository name.
    6. --docker_image_tag_extra:
        Extra suffix appended to the image tag (default: -latest).
    7. --docker_cache:
        Disabling this flag forces Docker to build all layers from scratch, ignoring cached layers (default: yes).
    8. --docker_rebuild:
        Rebuilds the Docker image even if one with the same tag already exists (default: False).
    9. --docker_noregenerate:
        Skip regeneration of the Dockerfile during execution (default: False).
    10. --docker_path:
        Path used as the Docker build context / Dockerfile location.
    11. --docker_gh_token:
        GitHub token made available during the image build.
    12. --docker_mlc_repo:
        MLC repo to clone inside the image (default: mlcommons@mlperf-automations).
    13. --docker_mlc_repo_branch:
        Branch of the MLC repo to clone inside the image (default: main).
    14. --docker_mlc_repo_path:
        Local path to an MLC repo to use inside the image.
    15. --docker_skip_mlc_sys_upgrade:
        Skip the system package upgrade step during image build.
    16. --docker_extra_sys_deps:
        Extra system dependencies to install during image build.
    17. --docker_copy_files:
        Additional files to copy into the image.
    18. --docker_user:
        Username to create/use inside the container (default: mlcuser).
    19. --docker_env:
        Environment variables to bake into the image.
    20. --docker_build_env:
        Environment variables used only at build time.
    21. --docker_system_site_packages:
        Allow the container venv to access system site-packages.

    Run-time options:
    22. --docker_dt or --docker_detached:
        Runs the specified script inside a Docker container in detached mode.
        By default, the Docker container is launched in interactive mode.
    23. --docker_it or --docker_interactive:
        Force interactive mode for the container.
    24. --docker_keep_detached:
        Keep the detached container running after the script finishes (default: False).
    25. --docker_reuse_existing:
        Reuse an already running container instead of starting a new one.
    26. --docker_all_gpus:
        Expose all host GPUs to the container.
    27. --docker_num_gpus:
        Number of GPUs to expose to the container.
    28. --docker_device:
        Host device(s) to pass into the container.
    29. --docker_port_maps:
        Port mappings between host and container.
    30. --docker_shm_size:
        Shared memory (/dev/shm) size for the container.
    31. --docker_privileged:
        Run the container in privileged mode.
    32. --docker_extra_run_args:
        Extra raw arguments appended to the docker run command.
    33. --docker_run_cmd_prefix:
        Prefix to prepend to the run command inside the container.
    34. --docker_pre_run_cmds:
        Commands to run inside the container before the main script.
    35. --docker_skip_run_cmd:
        Build the image but skip executing the script's run command.
    36. --docker_pass_user_id / --docker_use_host_user_id:
        Use the host user id inside the container (default: True).
    37. --docker_pass_user_group / --docker_use_host_group_id:
        Use the host group id inside the container (default: True).
    38. --docker_use_google_dns:
        Configure the container to use Google DNS.
    39. --docker_host_mlc_repos:
        Mount host MLC repos inside the container.
    40. --docker_real_run:
        Perform a real run instead of a fake/dry run.

    Output / lifecycle options:
    41. --docker_verbose or --docker_v:
        Enable verbose output during Docker operations.
    42. --docker_silent or --docker_s:
        Suppress output during Docker operations.
    43. --docker_upload or --docker_push_image:
        Push the built Docker image after execution.
    44. --docker_prune:
        Prune Docker resources as part of the run.
    45. --docker_mounts:
        Additional mounts (host:container) for the container.
    46. --docker_run_override:
        Run in the container even if docker run is disabled in the script meta.
    47. --docker_fake_run_deps:
        Fake-run the script dependencies during the image build.
    48. --docker_run_final_cmds:
        Commands to run at the end of the image build.
    49. --docker_mlc_repos:
        Additional MLC repos to make available inside the image.
    50. --docker_split_mlc_run_cmd:
        Emit a separate Dockerfile RUN step per dependency for better layer
        caching (ignored when --docker_cache=no).

    Example Command:

    mlc docker script --tags=detect,os -j
    mlcd detect,os -j

        """
        return self.call_script_module_function("docker", run_args)

    docker.__doc__ = docker_run.__doc__

    def apptainer(self, run_args):
        return self.apptainer_run(run_args)

    def apptainer_run(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: Apptainer
    ####################################################################################################################

    The `apptainer` action runs scripts inside an Apptainer containerized environment.

    An MLCFlow script can be executed inside Apptainer using either of the following syntaxes:

    1. Apptainer Run: mlc apptainer run --tags=<script tags> <run flags>
    2. Apptainer Script: mlc apptainer script --tags=<script tags> <run flags>

    Flags Available:

    Image build / definition-file options:
    1. --apptainer_base_image:
        Base image to build the Apptainer image from.
    2. --apptainer_os:
        Operating system for the generated definition file (default: ubuntu).
    3. --apptainer_os_version:
        OS version for the generated definition file.
    4. --apptainer_image_name:
        Explicit name for the built Apptainer image.
    5. --apptainer_path:
        Path used as the build context / definition-file location.
    6. --apptainer_noregenerate:
        Skip regeneration of the definition file during execution (default: False).
    7. --apptainer_rebuild:
        Rebuild the Apptainer image even if one already exists (default: False).
    8. --apptainer_gh_token:
        GitHub token made available during the image build.
    9. --apptainer_mlc_repo:
        MLC repo to clone inside the image (default: mlcommons@mlperf-automations).
    10. --apptainer_mlc_repo_branch:
        Branch of the MLC repo to clone inside the image (default: main).
    11. --apptainer_mlc_repo_path:
        Local path to an MLC repo to use inside the image.
    12. --apptainer_mlc_repos:
        Additional MLC repos to make available inside the image.
    13. --apptainer_host_mlc_repos:
        Copy the host's registered MLC repos into the image instead of cloning
        them at build time (mirrors --docker_host_mlc_repos).
    14. --apptainer_skip_mlc_sys_upgrade:
        Skip the system package upgrade step during image build.
    15. --apptainer_extra_sys_deps:
        Extra system dependencies to install during image build.
    16. --apptainer_copy_files:
        Additional files to copy into the image.
    17. --apptainer_env:
        Environment variables to bake into the image.
    18. --apptainer_sudo:
        Use sudo when building the image.
    19. --apptainer_ignore_fakeroot_cmd:
        Do not use the --fakeroot flag when building the image.

    Run-time options:
    20. --apptainer_dt or --apptainer_detached:
        Run the container detached as a background apptainer instance that
        stays alive after the run command (mirrors --docker_dt).
    21. --apptainer_it or --apptainer_interactive:
        Drop into an interactive shell inside the container after the run
        (mirrors --docker_it).
    22. --apptainer_nv:
        Enable NVIDIA GPU support (--nv) inside the container.
    23. --apptainer_rocm:
        Enable ROCm GPU support (--rocm) inside the container.
    24. --apptainer_bind:
        Bind-mount host path(s) into the container.
    25. --apptainer_writable:
        Run the container with a writable filesystem.
    26. --apptainer_writable_tmpfs:
        Run with a writable tmpfs overlay (default: True).
    27. --apptainer_cleanenv:
        Run with a clean environment (--cleanenv) (default: True).
    28. --apptainer_fakeroot:
        Run the container with --fakeroot.
    29. --apptainer_no_home:
        Do not mount the host home directory (--no-home).
    30. --apptainer_contain:
        Use a minimal /dev and empty other directories (--contain).
    31. --apptainer_containall:
        Contain filesystem and PID/IPC/env namespaces (--containall).
    32. --apptainer_overlay:
        Attach an overlay image to the container.
    33. --apptainer_sandbox:
        Run/build the container as a writable sandbox directory.
    34. --apptainer_network:
        Network configuration to use for the container.
    35. --apptainer_security_opt:
        Security options to apply to the container.
    36. --apptainer_extra_args:
        Extra raw arguments appended to the apptainer run command.
    37. --apptainer_run_cmd_prefix:
        Prefix to prepend to the run command inside the container.
    38. --apptainer_pre_run_cmds:
        Commands to run inside the container before the main script.
    39. --apptainer_skip_run_cmd:
        Build the image but skip executing the script's run command.
    40. --apptainer_real_run:
        Perform a real run instead of a fake/dry run.

    Output options:
    41. --apptainer_verbose or --apptainer_v:
        Enable verbose output during Apptainer operations.
    42. --apptainer_silent or --apptainer_s:
        Suppress output during Apptainer operations.
    43. --apptainer_mlc_local_dir:
        Writable host directory bound over the container's MLC local/cache
        directory (with --apptainer_host_mlc_repos); under --slurm_isolated it
        defaults to the isolated workspace's MLC local dir.
    44. --apptainer_fake_run_deps:
        Fake-run the script dependencies during the image build.
    45. --apptainer_run_final_cmds:
        Commands to run at the end of the image build.

    Example Command:

    mlc apptainer script --tags=detect,os -j
    mlca detect,os -j

    Flags Available (--apptainer_X takes priority over --docker_X for each option):

    1. --apptainer_rebuild / --docker_rebuild:
       Force rebuild of the Apptainer image even if it already exists.

    2. --apptainer_noregenerate / --docker_noregenerate:
       Skip regenerating the Apptainer definition file before running.

    3. --apptainer_mounts / --docker_mounts:
       List of bind mounts to pass to the container (host:container format).

    4. --apptainer_run_cmd_prefix / --docker_run_cmd_prefix:
       Command prefix to prepend before the mlcr command inside the container.

    5. --apptainer_verbose / --apptainer_v / --docker_verbose / --docker_v:
       Enable verbose output inside the container.

    6. --apptainer_silent / --apptainer_s / --docker_silent / --docker_s:
       Enable silent output inside the container.

    7. --apptainer_run_override / --docker_run_override:
       Force apptainer execution even if 'run' is set to False in script meta.

    All --docker_X options listed above are accepted as defaults when the
    corresponding --apptainer_X option is not provided. Docker-only options
    (e.g. --docker_dt, --docker_cache, --docker_shm_size) are not applicable
    to Apptainer and are ignored.

    Script meta.yaml keys:
    - ``docker``: base container settings (used by both mlcd and mlca).
    - ``apptainer``: apptainer-specific overrides; merged over ``docker`` settings.

        """
        return self.call_script_module_function("apptainer", run_args)

    apptainer.__doc__ = apptainer_run.__doc__

    def remote_run(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: remote-run
    ####################################################################################################################

    The `remote-run` action runs a shell command on a remote machine via ssh connection.


    Flags Available:

    1. --remote_host:
        IP or hostname for the remote machine (default: localhost)
    2. --remote_port:
        SSH port for the remote machine (default: 22)
    3. --remote_user:
        Username for SSH login on the remote machine
    4. --remote_password:
        Password for SSH authentication
    5. --remote_ssh_key_file:
        Path to the SSH private key file for authentication
    6. --remote_skip_host_verify:
        Skip SSH host key verification
    7. --remote_python_venv:
        Name of the Python virtual environment on the remote machine (default: mlcflow)
    8. --remote_pull_mlc_repos:
        Pull MLC repos on the remote machine before running
    9. --remote_copy_directory:
        Remote directory to copy files to (default: mlc-remote-artifacts)
    10. --remote_pre_run_cmds:
        Commands to run on the remote machine before the main script
    11. --remote_client_refresh:
        Refresh the SSH client connection
    12. --remote_mlcflow_upgrade:
        Upgrade mlcflow on the remote machine before running (the installer honours MLCFLOW_PIP_SPEC if set on the target host)
    13. --remote_no_internet:
        Use a locally available installer on the remote machine (incompatible with --remote_mlcflow_upgrade)
    14. --remote_isolated:
        Run in an isolated temporary workspace on remote host, set MLC_REPOS to
        that workspace, and clean it up on exit/signals. With the default
        relative --remote_python_venv, the venv is recreated for each run.
    15. --remote_isolated_base_dir:
        Base directory for creating the isolated temporary workspace (optional).
    16. --remote_post_run_cmds:
        Commands to run on the remote machine after the main script
    17. --remote_env.<KEY>=<value>:
        Environment variable to set on the remote machine (e.g., --remote_env.LC_ALL=C.UTF-8)
    18. --remote_shell:
        Shell that runs the commands on the remote machine (commands are piped to it)
    19. --remote_copy_mlc_repos:
        Copy local MLC repos to the remote machine (yes for all, or a list of repo names)
    20. --remote_mlc_repos_path:
        Remote directory for the copied MLC repos (default: MLC/repos)
    21. --remote_copy_back_mlc_cache:
        Copy the remote MLC cache back to the local machine after the run
    22. --remote_copy_back_mlc_cache_path:
        Local directory for the copied-back cache (default: local MLC cache)
    23. --remote_action:
        MLC action to run on the remote machine: run (default), docker, experiment,
        slurm-run, slurm-docker, slurm-apptainer, slurm-experiment

    Example Command:

    mlc remote-run script --tags=detect,os -j
    mlcrr detect,os -j

        """
        return self.call_script_module_function("remote_run", run_args)

    def run(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: Run
    ################################################################################

    The `run` action executes a script from an MLC repository.

    Example Command:

    mlc run script --tags=detect,os -j
    mlcr detect,os -j

    Options:

    1. -j or --json: Displays the output in JSON format.
    2. Instead of using `mlc run script --tags=`, you can simply use `mlcr`.
    3. *<Individual script inputs>: The `mlcr` command can accept additional inputs defined in the script's `input_mappings` metadata.
       Use `mlcr <tags> --help` to list the inputs and variations of a script.
    4. --mlc_isolate: Run in an isolated temporary directory with a fresh MLC_REPOS.
    5. --mlc_isolate_dir: Base directory for isolation (default: system temp dir).
    6. --mlc_isolate_clean: Auto-remove the isolated directory after the run.
    7. --mlc_input_file: Load run options from a YAML/JSON file (command-line options take precedence).
    8. --mlc_output: Write tmp-state.json and tmp-run-env.out after a successful run.
    9. --quiet: Do not ask questions; use defaults.
    10. -v or --verbose / -s or --silent: Verbose / silent output.
    11. --env.<KEY>=<value>: Set an environment variable for the script and its dependencies.
    12. --const.<KEY>=<value>: Set an environment variable that dependencies cannot override.
    13. --adr.<dep_name>.<key>=<value>: Customize a dependency, recursively (e.g., --adr.compiler.tags=gcc).
    14. --add_deps.<dep_name>.<key>=<value>: Customize a direct dependency only.
    15. --version, --version_min, --version_max, --version_max_usable: Constrain the version of the script.
    16. --new: Ignore cached results and run again.
    17. --renew: Rewrite the cache entry if it exists.
    18. --skip_cache / --force_cache: Do not cache / force caching (if the script allows it).
    19. --skip_remembered_selections: Do not reuse previously remembered selections.
    20. --fake_run: Run the dependencies but skip the main script.
    21. --fake_deps: Fake-run the dependencies.
    22. --print_deps / --print_readme / --print_env: Print the dependency commands / a README of the steps / the env before each native script.
    23. --dirty: Do not clean temporary files.
    24. --save_env: Save env and state to tmp-env.sh/bat and tmp-state.json.
    25. --shell: Save env and open a shell before running.
    26. --time / --space: Print execution time / disk space used.
    27. --ignore_script_error: Ignore error codes from native scripts.
    28. --dump_version_info: Dump the resolved versions of dependencies.
    29. --skip_sys_utils / --skip_sudo: Skip system utilities / sudo detection.
    30. --debug_script_tags / --debug_script: Open a shell before running the given (or current) script.
    31. --pause: Pause at the end of the main script.

    Generic script inputs (exported as MLC_<NAME>):
    --input, --output, --outdirname, --outbasename, --search_folder_path, --name,
    --extra_cache_tags, --skip_compile, --skip_run, --accept_license,
    --skip_system_deps, --git_ssh, --gh_token, --hf_token, --verify_ssl

        """
        if not run_args.get('tags') and not run_args.get('details'):
            return self.call_script_module_function("help", run_args)

        if str(run_args.get('mlc_isolate', '')
               ).lower() in ('true', 'yes', '1'):
            return self._run_isolated(run_args)

        return self.call_script_module_function("run", run_args)

    def _run_isolated(self, run_args):
        """Run a script in an isolated temporary directory with a fresh MLC_REPOS."""
        import tempfile
        import uuid
        import shutil

        isolate_dir = run_args.get('mlc_isolate_dir', '')
        isolate_clean = str(
            run_args.get(
                'mlc_isolate_clean',
                '')).lower() in (
            'true',
            'yes',
            '1')
        uid = uuid.uuid4().hex[:16]

        if isolate_dir:
            base = os.path.abspath(isolate_dir)
            if not os.path.isdir(base):
                return {'return': 1,
                        'error': f'mlc_isolate_dir does not exist: {base}'}
            tmp_dir = os.path.join(base, f'mlcflow-isolated-{uid}')
        else:
            tmp_dir = os.path.join(
                tempfile.gettempdir(),
                f'mlcflow-isolated-{uid}')

        os.makedirs(tmp_dir, exist_ok=True)
        logger.info(f"Isolated run directory: {tmp_dir}")

        orig_dir = os.getcwd()
        orig_repos = os.environ.get('MLC_REPOS')
        original_state = dict(self.__dict__)

        try:
            os.chdir(tmp_dir)
            os.environ['MLC_REPOS'] = os.path.join(tmp_dir, 'MLC')

            # Re-initialize parent with new MLC_REPOS so index/repos are fresh
            from .action import Action
            new_parent = Action()
            self.__dict__.update(vars(new_parent))
            self.parent = new_parent

            result = self.call_script_module_function("run", run_args)
        finally:
            self.__dict__.clear()
            self.__dict__.update(original_state)
            os.chdir(orig_dir)
            if orig_repos is not None:
                os.environ['MLC_REPOS'] = orig_repos
            elif 'MLC_REPOS' in os.environ:
                del os.environ['MLC_REPOS']

            if isolate_clean:
                logger.info(f"Cleaning up isolated directory: {tmp_dir}")
                shutil.rmtree(tmp_dir, ignore_errors=True)
            else:
                logger.info(f"Isolated run artifacts preserved at: {tmp_dir}")

        return result

    def test(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: test
    ####################################################################################################################

    The `test` action validates scripts that are configured with a `tests` section in `meta.yaml`.

    Example Command:

    mlc test script --tags=benchmark

        """
        return self.call_script_module_function("test", run_args)

    def doc(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: doc
    ####################################################################################################################

    The `doc` action creates automatic README for scripts from the contents in `meta.yaml`.

    Example Command:

    mlc doc script --tags=detect,os

        """
        return self.call_script_module_function("doc", run_args)

    def lint(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: lint
    ####################################################################################################################

    The `lint` action automatically formats the contents in `meta.yaml`.

    Example Command:

    mlc lint script --tags=detect,os

        """
        return self.call_script_module_function("lint", run_args)

    def help(self, run_args):
        # Internal function to call the help function in script automation
        # module.py
        return self.call_script_module_function("help", run_args)

    def list(self, args):
        """
    ####################################################################################################################
    Target: Script
    Action: List
    ####################################################################################################################

    The `list` action displays all scripts and their paths from repositories registered in MLC.

    Example Command:

    mlc list script

        """
        self.action_type = "script"
        # to fetch the details of all the scripts present in repos registered
        # in mlc
        run_args = {"fetch_all": True}

        res = self.search(run_args)
        if res['return'] > 0:
            return res

        logger.info(
            f"Listing all the scripts and their paths present in repos which are registered in MLC")
        print("......................................................")
        for item in res['list']:
            print(
                f"alias: {item.meta['alias'] if item.meta.get('alias') else 'None'}")
            print(f"Location: {item.path}")
            print("......................................................")

        return {"return": 0}

    def experiment(self, run_args):
        """
    ####################################################################################################################
    Target: Script
    Action: Experiment
    ####################################################################################################################

    The `experiment` action automates exploration runs of MLC scripts.

    Flags Available:

    1. --exp_tags:
        Comma-separated extra tags for the experiment run
    2. --exp_skip_state_save:
        Skip saving the system state during the experiment (default: False)
    3. --exp.<key>=<value>:
        Pass experiment-specific parameters using the `exp.` prefix (e.g., --exp.batch_size=32)

    In addition, all flags supported by the `run` action are also available.

    Example Command:

    mlc experiment script --tags=detect,os -j
    mlce detect,os -j

        """
        return self.call_script_module_function("experiment", run_args)

    def remote_experiment(self, run_args):
        """
    ################################################################################################################################################
    Target: Script
    Action: remote-experiment
    ################################################################################################################################################

    The `remote-experiment` action runs an experiment on a remote machine via ssh connection.

    Accepts all --remote_* flags from remote-run as well as all flags of
    the `experiment` action.

    Example Command:

    mlc remote-experiment script --tags=detect,os -j
    mlcre detect,os -j

        """
        run_args["remote_action"] = "experiment"
        return self.call_script_module_function("remote_run", run_args)

    def remote_docker(self, run_args):
        """
    ################################################################################################################################################
    Target: Script
    Action: remote-docker
    ################################################################################################################################################

    The `remote-docker` action runs a script inside a Docker container on a remote machine via ssh connection.

    Accepts all --remote_* flags from remote-run as well as all flags of
    the `docker` action.

    Example Command:

    mlc remote-docker script --tags=detect,os -j
    mlcrd detect,os -j

        """
        run_args["remote_action"] = "docker"
        return self.call_script_module_function("remote_run", run_args)

    def slurm_run(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: slurm-run
    ################################################################################

    The `slurm-run` action runs an MLC script on a SLURM cluster node via srun.

    Flags Available:

    1. --slurm_partition:
        SLURM partition to submit to
    2. --slurm_nodes:
        Number of nodes (default: 1)
    3. --slurm_ntasks:
        Number of tasks (default: 1)
    4. --slurm_ntasks_per_node:
        Number of tasks per node
    5. --slurm_cpus_per_task:
        Number of CPUs per task
    6. --slurm_gpus:
        Total number of GPUs
    7. --slurm_gpus_per_node:
        Number of GPUs per node
    8. --slurm_gpus_per_task:
        Number of GPUs per task
    9. --slurm_mem:
        Total memory (e.g., 16G)
    10. --slurm_mem_per_cpu:
        Memory per CPU (e.g., 4G)
    11. --slurm_mem_per_gpu:
        Memory per GPU (e.g., 8G)
    12. --slurm_time:
        Time limit (e.g., 01:00:00)
    13. --slurm_job_name:
        Job name
    14. --slurm_output:
        Output file pattern (e.g., slurm-%j.out)
    15. --slurm_error:
        Error file pattern (e.g., slurm-%j.err)
    16. --slurm_account:
        Account to charge
    17. --slurm_qos:
        Quality of service
    18. --slurm_constraint:
        Node feature constraint
    19. --slurm_exclusive:
        Request exclusive node access (default: False)
    20. --slurm_export:
        Environment export mode (default: ALL)
    21. --slurm_srun_extra_args:
        Additional arguments to pass directly to srun
    22. --slurm_python_venv:
        Python virtual environment name on the node (default: mlcflow)
    23. --slurm_pull_mlc_repos:
        Pull MLC repos on the node before running
    24. --slurm_pre_run_cmds:
        Commands to run on the node before the main script
    25. --slurm_post_run_cmds:
        Commands to run on the node after the main script
    26. --slurm_mlcflow_upgrade:
        Upgrade mlcflow on the SLURM node before running (the installer honours MLCFLOW_PIP_SPEC if set on the target host)
    27. --slurm_no_internet:
        Use a locally available installer on the SLURM node (incompatible with --slurm_mlcflow_upgrade)
    28. --slurm_isolated:
        Run in an isolated temporary workspace on the node, set MLC_REPOS to
        that workspace, and clean it up on exit/signals. With the default
        relative --slurm_python_venv, the venv is recreated for each run.
    29. --slurm_isolated_base_dir:
        Base directory for creating the isolated temporary workspace (optional).
    30. --slurm_copy_back_mlc_cache:
        Copy the node's MLC cache to a persistent location after the run
    31. --slurm_copy_back_mlc_cache_path:
        Destination for the copied cache (default: local MLC cache)

    Example Command:

    mlc slurm-run script --tags=detect,os
    mlcsr detect,os --slurm_partition=gpu --slurm_gpus=1 --slurm_time=01:00:00

        """
        return self.call_script_module_function("slurm_run", run_args)

    def slurm_docker(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: slurm-docker
    ################################################################################

    The `slurm-docker` action runs an MLC docker script on a SLURM cluster node
    via srun.  Accepts the same --slurm_* flags as slurm-run.

    Example Command:

    mlc slurm-docker script --tags=detect,os
    mlcsd detect,os --slurm_partition=gpu --slurm_gpus=1

        """
        return self.call_script_module_function("slurm_docker", run_args)

    def slurm_apptainer(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: slurm-apptainer
    ################################################################################

    The `slurm-apptainer` action runs an MLC apptainer script on a SLURM cluster
    node via srun.  Accepts the same --slurm_* flags as slurm-run.

    Example Command:

    mlc slurm-apptainer script --tags=detect,os
    mlcsa detect,os --slurm_partition=gpu --slurm_gpus=1

        """
        return self.call_script_module_function("slurm_apptainer", run_args)

    def slurm_experiment(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: slurm-experiment
    ################################################################################

    The `slurm-experiment` action runs an MLC experiment on a SLURM cluster node
    via srun.  Accepts the same --slurm_* flags as slurm-run.

    Example Command:

    mlc slurm-experiment script --tags=detect,os
    mlcse detect,os --slurm_partition=gpu

        """
        return self.call_script_module_function("slurm_experiment", run_args)

    def remote_slurm(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: remote-slurm
    ################################################################################

    The `remote-slurm` action connects to a remote machine via SSH and runs an
    MLC slurm-run script there.  Accepts all --remote_* flags from remote-run as
    well as all --slurm_* flags from slurm-run.

    Example Command:

    mlc remote-slurm script --tags=detect,os --remote_host=mycluster.example.com
    mlcrs detect,os --remote_host=mycluster.example.com --slurm_partition=gpu

        """
        return self.call_script_module_function("remote_slurm", run_args)

    def remote_slurm_experiment(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: remote-slurm-experiment
    ################################################################################

    The `remote-slurm-experiment` action connects to a remote machine via SSH
    and runs an MLC slurm-experiment script there.  Accepts all --remote_* flags
    from remote-run as well as all --slurm_* flags from slurm-run.

    Example Command:

    mlc remote-slurm-experiment script --tags=detect,os --remote_host=mycluster.example.com
    mlcres detect,os --remote_host=mycluster.example.com --slurm_partition=gpu

        """
        return self.call_script_module_function(
            "remote_slurm_experiment", run_args)

    def remote_slurm_docker(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: remote-slurm-docker
    ################################################################################

    The `remote-slurm-docker` action connects to a remote machine via SSH and
    runs an MLC slurm-docker script there.  Accepts all --remote_*, --slurm_*
    and --docker_* flags.

    Example Command:

    mlcrsd detect,os --remote_host=mycluster.example.com --slurm_partition=gpu

        """
        return self.call_script_module_function(
            "remote_slurm_docker", run_args)

    def remote_slurm_apptainer(self, run_args):
        """
    ################################################################################
    Target: Script
    Action: remote-slurm-apptainer
    ################################################################################

    The `remote-slurm-apptainer` action connects to a remote machine via SSH
    and runs an MLC slurm-apptainer script there.  Accepts all --remote_*,
    --slurm_* and --apptainer_* flags.

    Example Command:

    mlcrsa detect,os --remote_host=mycluster.example.com --slurm_partition=gpu

        """
        return self.call_script_module_function(
            "remote_slurm_apptainer", run_args)


class ScriptExecutionError(Exception):
    def __init__(self, message, script_name=None, repo_alias=None,
                 module_path=None, run_args=None, version_info_file=None,
                 error_code=None, error_guidance=None):
        super().__init__(message)
        self.script_name = script_name
        self.repo_alias = repo_alias
        self.module_path = module_path
        self.run_args = run_args or {}
        self.version_info_file = version_info_file
        self.error_code = error_code
        self.error_guidance = error_guidance
