from .logger import logger
import os
import json
import yaml
from .repo import Repo
from datetime import datetime
from .meta_schema import validate_meta
from contextlib import contextmanager
from filelock import FileLock, Timeout


class CustomJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Repo):
            # Customize how to serialize the Repo object
            return {
                "path": obj.path,
                "meta": obj.meta,
            }
        # For other unknown types, use the default behavior
        return super().default(obj)


class Index:
    def __init__(self, repos_path, repos):
        """
        Initialize the Index class.

        Args:
            repos_path (str): Path to the base folder containing repositories.
        """
        self.repos_path = repos_path
        self.repos = repos

        logger.debug(f"Repos path for Index: {self.repos_path}")
        self.index_files = {
            "script": os.path.join(repos_path, "index_script.json"),
            "cache": os.path.join(repos_path, "index_cache.json"),
            "experiment": os.path.join(repos_path, "index_experiment.json")
        }
        self.indices = {key: [] for key in self.index_files.keys()}
        # uid -> serialized entry as last seen on disk, to detect own changes
        self._synced = {key: {} for key in self.index_files.keys()}
        self.modified_times_file = os.path.join(
            repos_path, "modified_times.json")
        self.modified_times = self._load_modified_times()
        self._load_existing_index()
        self.build_index()

    def _get_stored_mtime(self, key):
        """
        Helper method to safely extract mtime from stored data.
        Handles both old format (direct mtime) and new format (dict with mtime key).
        """
        old = self.modified_times.get(key)
        if old is None:
            return None
        return old["mtime"] if isinstance(old, dict) else old

    def _load_modified_times(self):
        """
        Load stored mtimes to check for changes in scripts.
        """
        lock_file = self.modified_times_file + ".lock"
        try:
            with self._file_lock_with_incremental_timeout(lock_file):
                # logger.debug(f"Lock acquired at {lock_file} for Loading Modified Times")

                if os.path.exists(self.modified_times_file):
                    # logger.info(f"Loading modified times from {self.modified_times_file}")
                    with open(self.modified_times_file, "r") as f:
                        return json.load(f)
                else:
                    return {}

        except Timeout:
            logger.warning(f"Timeout acquiring lock {lock_file}")
            return {}

        except Exception as e:
            logger.error(f"Error acquiring lock {lock_file}: {e}")
            return {}

    @contextmanager
    def _file_lock_with_incremental_timeout(
            self, lock_file, timeout_seconds=60):
        """
        Acquire a file lock by waiting up to a minute, then retrying once if it times out.
        """
        try:
            with FileLock(lock_file, timeout=timeout_seconds):
                yield  # Control goes to the caller's 'with' block while the file lock is held
                return
        except Timeout:
            logger.warning(
                f"Timeout acquiring lock {lock_file} after {int(timeout_seconds)}s. "
                f"Retrying once for another {int(timeout_seconds)}s..."
            )

        with FileLock(lock_file, timeout=timeout_seconds):
            yield

    def _save_modified_times(self):
        """
        Save updated mtimes in modified_times json file.
        """
        lock_file = self.modified_times_file + ".lock"
        try:
            with self._file_lock_with_incremental_timeout(lock_file):
                # logger.debug(f"Lock acquired at {lock_file} for Saving Modified Times")

                # logger.debug(f"Saving modified times to {self.modified_times_file}")
                with open(self.modified_times_file, "w") as f:
                    json.dump(self.modified_times, f, indent=4)

        except Timeout:
            logger.warning(
                f"Timeout acquiring lock {lock_file}, skipping modified times save")

        except Exception as e:
            logger.error(f"Error saving modified times: {e}")

    @staticmethod
    def _serialize(entry):
        return json.dumps(entry, sort_keys=True, cls=CustomJSONEncoder)

    def _read_index_file(self, folder_type):
        """
        Return (entries, synced) from disk. The caller must hold the file lock.
        """
        with open(self.index_files[folder_type], "r") as f:
            entries = json.load(f)
        synced = {e["uid"]: self._serialize(e) for e in entries}
        # Convert repo dicts back into Repo objects
        for item in entries:
            if isinstance(item.get("repo"), dict):
                item["repo"] = Repo(**item["repo"])
        return entries, synced

    def _load_existing_index(self):
        """
        Load previously saved index to allow incremental updates.
        """
        for folder_type, file_path in self.index_files.items():
            lock_file = file_path + ".lock"
            self._synced[folder_type] = {}
            try:
                with self._file_lock_with_incremental_timeout(lock_file):
                    # logger.debug(f"Lock acquired at {lock_file} for Loading Index for {folder_type}")

                    if os.path.exists(file_path):
                        # logger.info(f"Loading existing index for {folder_type}")
                        self.indices[folder_type], self._synced[folder_type] = (
                            self._read_index_file(folder_type))
                    else:
                        self.indices[folder_type] = []

            except Timeout:
                logger.error(f"Timeout acquiring lock {lock_file}")
                self.indices[folder_type] = []

            except (json.JSONDecodeError, IOError, KeyError, TypeError) as e:
                logger.warning(f"Failed to load index for {folder_type}: {e}")
                self.indices[folder_type] = []   # fall back to empty index

    def add(self, meta, folder_type, path, repo):
        if not repo:
            logger.error(f"Repo for index add for {path} is none")
            return

        unique_id = meta['uid']
        alias = meta['alias']
        tags = meta['tags']

        index = self.get_index(folder_type, unique_id)

        if index == -1:
            self.indices[folder_type].append({
                "uid": unique_id,
                "tags": tags,
                "alias": alias,
                "path": path,
                "repo": repo
            })
            self._save_indices()

    def get_index(self, folder_type, uid):
        for index in range(len(self.indices[folder_type])):
            if self.indices[folder_type][index]["uid"] == uid:
                return index
        return -1

    def update(self, meta, folder_type, path, repo):
        uid = meta['uid']
        alias = meta['alias']
        tags = meta['tags']
        index = self.get_index(folder_type, uid)
        if index == -1:  # add it
            self.add(meta, folder_type, path, repo)
            logger.debug(f"Index update failed, new index created for {uid}")
        else:
            self.indices[folder_type][index] = {
                "uid": uid,
                "tags": tags,
                "alias": alias,
                "path": path,
                "repo": repo
            }
        self._save_indices()

    def rm(self, meta, folder_type, path, save=True):
        uid = meta['uid']
        index = self.get_index(folder_type, uid)
        if index == -1:
            logger.warning(
                f"Index is not having the {folder_type} item {path}")
        else:
            del (self.indices[folder_type][index])
        if save:
            self._save_indices()

    def reload(self):
        """Re-read the index files without scanning the repos."""
        self._load_existing_index()

    def save(self):
        """Persist all in-memory indices to disk (for batched callers)."""
        self._save_indices()

    def get_item_mtime(self, file):
        latest = 0
        t = os.path.getmtime(file)
        if t > latest:
            latest = t
        return latest

    def _index_single_repo(self, repo, repos_changed=False,
                           current_item_keys=None):
        repo_path = repo.path
        if not os.path.isdir(repo_path):
            return False

        changed = False

        for folder_type in ["script", "cache", "experiment"]:
            folder_path = os.path.join(repo_path, folder_type)
            if not os.path.isdir(folder_path):
                continue

            indexed_paths = {
                os.path.normpath(item.get("path", ""))
                for item in self.indices[folder_type]}
            indexed_uids = {
                item.get("uid") for item in self.indices[folder_type]}

            for automation_dir in os.listdir(folder_path):
                automation_path = os.path.join(folder_path, automation_dir)
                if not os.path.isdir(automation_path):
                    continue

                yaml_path = os.path.join(automation_path, "meta.yaml")
                json_path = os.path.join(automation_path, "meta.json")

                if os.path.isfile(yaml_path):
                    config_path = yaml_path
                    with open(config_path, "r") as f:
                        data = yaml.safe_load(f) or {}
                elif os.path.isfile(json_path):
                    config_path = json_path
                    try:
                        with open(config_path, "r") as f:
                            data = json.load(f) or {}
                    except (json.JSONDecodeError, IOError) as e:
                        logger.warning(
                            f"Skipping {config_path}: could not read meta ({e})")
                        continue
                else:
                    # No config file found, remove from index if exists
                    delete_flag = False

                    # Check and remove both possible config paths from
                    # modified_times
                    for config_name in ["meta.yaml", "meta.json"]:
                        config_key = os.path.join(automation_path, config_name)
                        if config_key in self.modified_times:
                            del self.modified_times[config_key]
                            delete_flag = True

                    # Use exact path matching instead of substring
                    if any(
                            item["path"] == automation_path for item in self.indices[folder_type]):
                        logger.debug(
                            f"Removed index entry (if it exists) for {folder_type} : {automation_dir}")
                        delete_flag = True
                        self._remove_index_entry(automation_path)

                    if delete_flag:
                        changed = True
                    continue

                if current_item_keys is not None:
                    current_item_keys.add(config_path)
                mtime = self.get_item_mtime(config_path)
                old_mtime = self._get_stored_mtime(config_path)

                # Skip if unchanged, unless the entry is missing from the
                # index (e.g. a concurrent mlc process saved the index
                # without it). A missing entry whose uid is indexed under
                # another path is a duplicate uid and stays skipped.
                if old_mtime == mtime and not repos_changed:
                    if os.path.normpath(automation_path) in indexed_paths:
                        continue
                    if not isinstance(data, dict) or not data.get(
                            "uid") or data.get("uid") in indexed_uids:
                        continue
                    logger.debug(
                        f"Re-indexing {folder_type} missing from index: "
                        f"{automation_path}")

                # Validate script meta against schema during indexing if meta
                # changed or repos changed
                if folder_type == "script":
                    # logger.debug(f"-----Meta changed for {automation_path}, validating against schema... -----")
                    errors, warnings = validate_meta(data, config_path)
                    for e in errors:
                        logger.error(f"Meta validation error: {e}")
                    for w in warnings:
                        logger.debug(f"Meta validation warning: {w}")
                    if errors:
                        raise ValueError(
                            f"Meta validation failed for {config_path}. Fix the above error(s) and try again.")

                self.modified_times[config_path] = {
                    "mtime": mtime,
                    "date_time": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
                }

                # meta file changed, so reindex
                self._process_config_file(
                    config_path, folder_type, automation_path, repo)
                changed = True

        return changed

    def build_index(self, force_rebuild=False):
        """
        Build shared indices for script, cache, and experiment folders across all repositories.

        Returns:
            None
        """

        # track all currently detected item paths
        current_item_keys = set()
        changed = False

        # load modified times
        self.modified_times = self._load_modified_times()

        # if any index file is missing, force full rebuild
        missing_indices = []
        for index_type, index_path in self.index_files.items():
            if not os.path.exists(index_path):
                missing_indices.append(index_type)

        if missing_indices:
            logger.warning(
                f"Missing index files: {', '.join(missing_indices)}. Forcing full index rebuild...")
            self.modified_times = {}
            self.indices = {k: [] for k in self.index_files.keys()}
            force_rebuild = True

        # index each repo
        for repo in self.repos:
            repo_changed = self._index_single_repo(
                repo, force_rebuild, current_item_keys)
            if repo_changed:
                changed = True

        # remove deleted scripts
        deleted_keys = set(self.modified_times) - current_item_keys
        for key in deleted_keys:
            folder_key = os.path.dirname(key)
            logger.warning(f"Detected deleted item: {key}")
            logger.debug(f"Removing index entry for folder: {folder_key}")
            del self.modified_times[key]
            self._remove_index_entry(folder_key)
            changed = True
        if deleted_keys:
            logger.debug(
                f"Deleted keys removed from modified times and indices: {deleted_keys}")

        # Reconcile against the filesystem. Entries added via add()/update()
        # (e.g. caches written during a script run) are never recorded in
        # modified_times, so the deleted-key check above cannot catch them
        # once their folder is removed out-of-band. Drop any index entry
        # whose folder no longer exists, scoped to repos currently present
        # so an empty/unavailable repo list can never wipe a valid index.
        repo_prefixes = [
            os.path.normpath(r.path) for r in self.repos
            if getattr(r, 'path', None)
        ]
        if repo_prefixes:
            for ft in self.indices:
                kept = []
                for item in self.indices[ft]:
                    path = item.get('path', '')
                    norm = os.path.normpath(path) if path else ''
                    under_known_repo = any(
                        norm == rp or norm.startswith(rp + os.sep)
                        for rp in repo_prefixes
                    )
                    if under_known_repo and not os.path.exists(path):
                        logger.warning(
                            f"Removing stale {ft} index entry whose folder "
                            f"no longer exists: {path}")
                        for mt_key in [
                                k for k in self.modified_times
                                if os.path.normpath(k) == norm
                                or os.path.normpath(k).startswith(norm + os.sep)]:
                            del self.modified_times[mt_key]
                        changed = True
                        continue
                    kept.append(item)
                self.indices[ft] = kept

        if force_rebuild or changed:
            logger.debug(
                "Changes detected, saving updated index and modified times.")
            self._save_modified_times()
            self._save_indices(rewrite=force_rebuild)

    def _remove_index_entry(self, key):
        logger.debug(f"Removing index entry for path: {key}")
        # Normalize paths for comparison
        normalized_key = os.path.normpath(key)
        for ft in self.indices:
            original_count = len(self.indices[ft])
            self.indices[ft] = [
                item for item in self.indices[ft]
                if os.path.normpath(item["path"]) != normalized_key
            ]
            removed_count = original_count - len(self.indices[ft])
            if removed_count > 0:
                logger.debug(
                    f"Removed {removed_count} item(s) from {ft} index")

    def _delete_index_entries(self, folder_type, key, value):
        """
        Remove index entries matching for the same path or same UID.
        """
        # logger.debug(f"Deleting index entries in {folder_type} where {key} == {value}")
        self.indices[folder_type] = [
            item for item in self.indices[folder_type]
            if item.get(key) != value
        ]

    def _process_config_file(
            self, config_file, folder_type, folder_path, repo):
        """
        Process a single configuration file (meta.json or meta.yaml) and
        add its data to the corresponding index when the configuration file appears to be changed.

        Args:
            config_file (str): Path to the configuration file.
            folder_type (str): Type of folder (script, cache, or experiment).
            folder_path (str): Path to the folder containing the configuration file.

        Returns:
            None
        """
        if config_file is None:
            logger.debug(f"No meta file in {folder_path}, skipping")
            return

        try:
            # Determine the file type based on the extension
            if config_file.endswith(".yaml") or config_file.endswith(".yml"):
                with open(config_file, "r") as f:
                    data = yaml.safe_load(f) or {}
            elif config_file.endswith(".json"):
                with open(config_file, "r") as f:
                    data = json.load(f) or {}
            else:
                logger.warning(
                    f"Skipping {config_file}: Unsupported file format.")
                return

            if not isinstance(data, dict):
                logger.warning(
                    f"Skipping {config_file}: Invalid or empty meta")
                return
            # Extract necessary fields
            unique_id = data.get("uid")
            if not unique_id:
                logger.warning(f"Skipping {config_file}: missing uid")
                return
            tags = data.get("tags", [])
            alias = data.get("alias", None)

            # Remove stale entry for the same meta file path if exists
            self._delete_index_entries(folder_type, "path", folder_path)

            # Remove index entry with the same UID for other meta file if
            # exists
            self._delete_index_entries(folder_type, "uid", unique_id)

            self.indices[folder_type].append({
                "uid": unique_id,
                "tags": tags,
                "alias": alias,
                "path": folder_path,
                "repo": repo
            })

        except Exception as e:
            logger.error(f"Error processing {config_file}: {e}")

    def _save_indices(self, rewrite=False):
        """
        Apply the changes made by this process to the JSON files, keeping
        entries written by other processes since they were last read.
        Files without changes are only written if rewrite is set.

        Returns:
            None
        """
        # logger.info(self.indices)
        for folder_type in self.indices:
            output_file = self.index_files[folder_type]
            lock_file = output_file + ".lock"
            try:
                with self._file_lock_with_incremental_timeout(lock_file):
                    # logger.debug(f"Lock acquired at {lock_file} for Saving Index for {folder_type}")

                    self._merge_and_write(folder_type, output_file, rewrite)
                    # logger.debug(f"Shared index for {folder_type} saved to {output_file}.")

            except Timeout:
                logger.error(f"Timeout acquiring lock {lock_file}")

            except Exception as e:
                logger.error(
                    f"Error saving shared index for {folder_type}: {e}")

    def _merge_and_write(self, folder_type, output_file, rewrite=False):
        synced = self._synced[folder_type]
        current = {e["uid"]: e for e in self.indices[folder_type]}
        serialized = {uid: self._serialize(e) for uid, e in current.items()}
        changed = {uid for uid in current
                   if serialized[uid] != synced.get(uid)}
        removed = set(synced) - set(current)

        exists = os.path.exists(output_file)
        if exists and not changed and not removed and not rewrite:
            return

        on_disk = []
        if exists:
            try:
                on_disk, _ = self._read_index_file(folder_type)
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                logger.warning(
                    f"Rewriting unreadable {folder_type} index: {e}")
                exists = False

        # Without a readable file there is nothing to merge with
        own = changed if exists else set(current)
        merged = {e["uid"]: e for e in on_disk if e["uid"] not in removed}
        merged.update({uid: current[uid] for uid in current if uid in own})
        entries = list(merged.values())

        # Serialized before opening so that a failure cannot truncate the file
        content = json.dumps(entries, indent=4, cls=CustomJSONEncoder)
        with open(output_file, "w") as f:
            f.write(content)

        self.indices[folder_type] = entries
        self._synced[folder_type] = {
            e["uid"]: self._serialize(e) for e in entries}

    def add_repo(self, repo):
        """
        Incrementally index a newly registered repository.
        """
        changed = self._index_single_repo(repo, repos_changed=True)

        if changed:
            self._save_indices()
            self._save_modified_times()

    def remove_repo_from_index(self, repo_path):
        """
        Remove all index entries and modified times belonging to a repo.
        Called when a repo is unregistered from repos.json.
        """

        logger.info(f"Removing repo from index: {repo_path}")
        changed = False

        # remove index entries
        for folder_type in self.indices:
            before = len(self.indices[folder_type])
            self.indices[folder_type] = [
                item for item in self.indices[folder_type]
                if not item["path"].startswith(repo_path)
            ]
            if len(self.indices[folder_type]) != before:
                changed = True

        # remove modified times
        keys_to_delete = [
            k for k in self.modified_times
            if k.startswith(repo_path)
        ]

        for k in keys_to_delete:
            del self.modified_times[k]
            changed = True

        if changed:
            self._save_indices()
            self._save_modified_times()
