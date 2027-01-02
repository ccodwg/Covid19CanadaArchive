# ia.py: Upload Canadian COVID-19 Data Archive ZIPs and update metadata on archive.org
# https://github.com/ccodwg/Covid19CanadaArchive
# Maintainer: Jean-Paul R. Soucy
#
# Run from the repository root with uv installed. Configure credentials once before writing:
#   uvx --from internetarchive ia configure
#
# Create or replace one or more prepared dataset ZIPs and sync their metadata:
#   uv run --with internetarchive ia.py --upload /path/to/cc19da_UUID1.zip --dry-run
#   uv run --with internetarchive ia.py --upload /path/to/cc19da_UUID1.zip /path/to/cc19da_UUID2.zip
# Replacements do not save the old ZIP in IA file history. Dry runs only read IA metadata.
#
# Preview changes (replace UUID1 and UUID2 with actual UUIDs):
#   uv run --with internetarchive ia.py --dry-run
#   uv run --with internetarchive ia.py --uuid UUID1 UUID2 --dry-run
#   uv run --with internetarchive ia.py --uuid datasets --dry-run
#
# Apply changes to selected items or to the entire catalogue:
#   uv run --with internetarchive ia.py --uuid UUID1 UUID2
#   uv run --with internetarchive ia.py --uuid datasets  # sync only datasets.json
#   uv run --with internetarchive ia.py  # updates ALL items and syncs cc19da_ops/datasets.json

import argparse
import hashlib
import json
import time
from html import escape
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile

import internetarchive as ia

# load and unpack datasets.json
catalogue = Path('datasets.json').read_bytes()
ds_raw = json.loads(catalogue)

ds = {}
for a in ds_raw:
    for d in ds_raw[a].keys():
        for i in range(len(ds_raw[a][d])):
            ds[ds_raw[a][d][i]['uuid']] = ds_raw[a][d][i]

# generate title for UUID
def gen_title(uuid):
    return f"{ds[uuid]['id_name']} [Canadian COVID-19 Data Archive]"

# generate HTML description for UUID
def gen_description(uuid):
    # get data
    d = ds[uuid]
    # define group
    meta_group = d['metadata']['meta_group_1']
    if d['metadata'].get('meta_group_2'):
        meta_group += f" / {d['metadata']['meta_group_2']}"
    # add mandatory fields
    descr = f'''
    <div>
        <a href="https://github.com/ccodwg/Covid19CanadaArchive">Canadian COVID-19 Data Archive</a><br>
        ID name: {d['id_name']}<br>
        Group: {meta_group}<br>
        File group: <a href="{d['metadata']['meta_url']}">{d['metadata']['meta_url_name']}</a><br>
        File name: {d['metadata']['meta_name']}<br>
    '''
    if 'url_fun_python' in d:
        descr += f'Dynamic URL retrieved from: <a href="{d["metadata"]["meta_url"]}">{d["metadata"]["meta_url"]}</a><br>'
    elif d.get('url') and d['url'] != 'NA':
        # Internet Archive encodes extra # characters in the link target.
        base, separator, fragment = d['url'].partition('#')
        href = base + separator + fragment.replace('#', '%23')
        descr += f'URL: <a href="{href}">{d["url"]}</a><br>'
    descr += f'''
        UUID: <a href="https://raw.githubusercontent.com/ccodwg/Covid19CanadaArchive-index/main/uuid/json/{d['uuid']}.json">{d['uuid']}</a><br>
        File path: {d['dir_parent']}/{d['dir_file']}/{d['file_name']}.{d['file_ext']}<br>
    '''
    # link directly to supplementary files inside the item's ZIP
    if d.get('supplementary'):
        item = gen_item_name(uuid)
        zip_url = f'https://archive.org/download/{item}/{item}.zip'
        descr += '<br><strong>Supplementary files</strong><ul>'
        for path, label in d['supplementary'].items():
            member = quote(f'supplementary/{path}', safe='')
            descr += f'<li><a href="{zip_url}/{member}">{escape(label)}</a></li>'
        descr += '</ul>'
    # add optional fields
    if 'notes_data' in d.get('notes', {}):
        descr += f'<br>Data notes: {d["notes"]["notes_data"]}<br>'
    if 'notes_usage' in d.get('notes', {}):
        descr += f'<br>Usage notes: {d["notes"]["notes_usage"]}<br>'
    if 'notes_misc' in d.get('notes', {}):
        descr += f'<br>Misc notes: {d["notes"]["notes_misc"]}<br>'
    # close tag
    descr += '</div>'
    # return
    return descr

# generate subjects for UUID
def gen_subjects(uuid):
    subjects = ['covid-19', 'canada']
    # add province/territory
    all_pt = [
        'alberta', 'british columbia', 'manitoba',
        'new brunswick', 'newfoundland and labrador',
        'northwest territories', 'nova scotia', 'nunavut',
        'ontario', 'prince edward island', 'quebec',
        'saskatchewan', 'yukon']
    pt = next((i.lower() for i in all_pt if i.lower() in
               ds[uuid]['metadata'].get('meta_group_1', "").lower() or
               i.lower() in ds[uuid]['metadata'].get('meta_group_2', "").lower()),
               None)
    if pt:
        subjects.append(pt)
    # add CC19DA
    subjects.append('cc19da')
    # return
    return subjects

# generate license for UUID
def gen_license(uuid):
    if 'meta_licence_url' in ds[uuid]['metadata']:
        return ds[uuid]['metadata']['meta_licence_url']
    else:
        return None

# generate metadata for UUID
def gen_metadata(uuid):
    # generate title
    title = gen_title(uuid)
    # generate description
    descr = gen_description(uuid)
    # generate subjects
    subjects = gen_subjects(uuid)
    # generate metadata
    md = {
        'title': title,
        'mediatype': 'data',
        'date': {  # Date of receipt for access to information disclosures
            '58d1fdaa-25a2-42b6-85f6-806377798e7e': '2026-10-29',
            '6cad1b76-d211-4e2d-b9fd-4f5006e94208': '2026-12-09',
            'fd8fbaab-108b-42b6-b9e5-a5c32a26c661': '2023-01-31',
        }.get(uuid, '2024-01-31'),
        'description': descr,
        'subject': subjects,
        'creator': 'Canadian COVID-19 Data Archive',
        'language': ['English', 'French']
        }
    # add license, if available
    license = gen_license(uuid)
    if license:
        md['licenseurl'] = license
    # return
    return md

# generate item name
def gen_item_name(uuid):
    return 'cc19da_' + uuid

# compare generated metadata with archive.org metadata
def metadata_equal(key, generated, existing):
    if key == 'description' and isinstance(existing, str):
        existing = existing.replace(' rel="ugc nofollow"', '')
        existing = existing.replace('<br />', '<br>')
        generated = generated.strip().replace('<br></div>', '</div>')
        existing = existing.strip().replace('<br></div>', '</div>')

    return generated == existing

# Use the same comparison for metadata-only updates and existing dataset uploads.
def sync_metadata(item, md, dry_run=False):
    changed = any(
        not metadata_equal(key, value, item.metadata.get(key))
        for key, value in md.items()
    )

    if not changed:
        print(f'Metadata unchanged: {item.identifier}')
    elif dry_run:
        print(f'Would update metadata: {item.identifier}')
    else:
        print(f'Updating metadata: {item.identifier}', flush=True)
        response = item.modify_metadata(md)
        response.raise_for_status()
        result = response.json()
        if not result.get('success'):
            raise RuntimeError(f'Metadata update failed for {item.identifier}: {result}')
        time.sleep(1)

def update_uuid_metadata(uuid, dry_run=False):
    md = gen_metadata(uuid)
    item = ia.get_item(gen_item_name(uuid))
    if not item.exists:
        print(f'Missing item: {item.identifier} (use --upload to create it)')
        return
    sync_metadata(item, md, dry_run)

def dataset_zip_uuid(path):
    """Require the canonical filename and a nonempty, readable ZIP directory."""
    uuid = path.stem.removeprefix('cc19da_')
    if uuid not in ds or path.name != gen_item_name(uuid) + '.zip':
        raise ValueError(f'Expected cc19da_<catalogue UUID>.zip: {path}')
    if not path.is_file():
        raise ValueError(f'Not a file: {path}')
    with ZipFile(path) as archive:
        if not any(not member.is_dir() for member in archive.infolist()):
            raise ValueError(f'Empty dataset ZIP: {path}')
    return uuid

def upload_dataset(zip_path, dry_run=False):
    """Publish an existing ZIP as-is. Only a new item gets metadata on the PUT."""
    path = Path(zip_path)
    uuid = dataset_zip_uuid(path)
    identifier = gen_item_name(uuid)
    md = gen_metadata(uuid)
    item = ia.get_item(identifier)
    if item.is_dark or (item.exists and item.metadata.get('identifier') != identifier):
        raise RuntimeError(f'Cannot confirm the existing IA item: {identifier}')

    new_item = not item.exists
    remote = item.get_file(path.name)
    action = 'Create' if new_item else ('Replace' if remote.exists else 'Add')
    with path.open('rb') as body:
        # Compare against IA file metadata without downloading the previous ZIP.
        unchanged = False
        if remote.md5 and str(remote.size) == str(path.stat().st_size):
            print(f'Checking MD5: {path.name}', flush=True)
            digest = hashlib.md5(usedforsecurity=False)
            for chunk in iter(lambda: body.read(1024 * 1024), b''):
                digest.update(chunk)
            unchanged = digest.hexdigest() == remote.md5
            body.seek(0)

        if unchanged:
            print(f'ZIP unchanged: {path.name}')
        elif dry_run:
            print(f'Would {action.lower()}: {identifier}/{path.name}')
            if new_item:
                print(f'Would set initial metadata: {identifier}')
        else:
            print(f'{action}: {identifier}/{path.name}', flush=True)
            response = item.upload_file(
                body, key=path.name, metadata=md if new_item else None,
                headers={'x-archive-keep-old-version': '0'},
                verify=True, verbose=True, queue_derive=True,
            )
            response.raise_for_status()
            print(f'Uploaded: {path.name}')

    if not new_item:
        sync_metadata(item, md, dry_run)

def sync_catalogue(dry_run=False):
    item = ia.get_item('cc19da_ops')
    checksum = hashlib.md5(catalogue, usedforsecurity=False).hexdigest()
    if item.get_file('datasets.json').md5 == checksum:
        print('Catalogue unchanged: cc19da_ops/datasets.json')
    elif dry_run:
        print('Would replace cc19da_ops/datasets.json')
    else:
        # Preserve the operational catalogue's separate revision history.
        item.upload_file(BytesIO(catalogue), key='datasets.json', verify=True,
                         headers={'x-archive-keep-old-version': '1'})
        print(f'Uploaded cc19da_ops/datasets.json (MD5 {checksum})')

# update selected UUIDs, or all by default
def update_metadata(uuids=None, dry_run=False):
    sync_datasets = uuids is None or 'datasets' in uuids
    if uuids is None:
        uuids = list(ds)
    else:
        uuids = [u for u in uuids if u != 'datasets']

    for i, uuid in enumerate(uuids, 1):
        print(f'[{i}/{len(uuids)}] ', end='')
        update_uuid_metadata(uuid, dry_run=dry_run)

    if sync_datasets:
        sync_catalogue(dry_run=dry_run)

# command line interface
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--uuid', nargs='+', help='Item UUIDs and/or "datasets" to sync datasets.json')
    mode.add_argument('--upload', nargs='+', type=Path, metavar='ZIP',
                      help='Create or replace cc19da_<UUID>.zip files and sync their metadata')
    parser.add_argument('--dry-run', action='store_true', help='Read IA metadata without writing')
    args = parser.parse_args()

    if args.upload:
        # Preflight the entire batch before the first remote write.
        try:
            uuids = [dataset_zip_uuid(path) for path in args.upload]
        except (OSError, BadZipFile, ValueError) as exc:
            parser.error(str(exc))
        if len(set(uuids)) != len(uuids):
            parser.error('Specify only one ZIP per dataset')
        for i, path in enumerate(args.upload, 1):
            print(f'[{i}/{len(args.upload)}] {path}', flush=True)
            upload_dataset(path, dry_run=args.dry_run)
    else:
        update_metadata(args.uuid, dry_run=args.dry_run)
