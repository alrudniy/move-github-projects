# github_project_copy.py
# This script copies items ("tickets") from a personal GitHub Project (Projects v2)
# to an Organization Project (Projects v2). See inline docs for usage.
# Author: ChatGPT
# Date: 2025-11-11

import os
import sys
import time
import requests
from typing import Dict, List, Optional, Tuple

GRAPHQL = "https://api.github.com/graphql"

# =========================
# ====== CONFIGURE ME =====
# =========================
# to set the token, use command in Windows: 
# setx GITHUB_TOKEN "your_new_token_here"
# After setting it, open a new terminal

#GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "WRITE_YOUR_TOKEN_HERE")


# Source: your personal project
SRC_OWNER = "alrudniy"          # user login (for personal project)
## Opportunity
## SRC_PROJECT_NUMBER = 7               # the "Project number" visible in project URL
## Discovery
SRC_PROJECT_NUMBER = 6

# Destination: organization project
DST_OWNER = "drew-csci"               # org login
## Opportunity
## DST_PROJECT_NUMBER = 3               # destination project number
## Discovery
DST_PROJECT_NUMBER = 4



# Behavior for items that are linked Issues in the source project
DUPLICATE_ISSUES = False             # False -> just add the same Issue to destination project
DEST_REPO = "your-org/your-repo"     # Only used if DUPLICATE_ISSUES=True

# Rate-limit backoff
BACKOFF = 1.0

def gh(query: str, variables: Dict = None) -> Dict:
    headers = {
        "Authorization": f"bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json"
    }
    for attempt in range(5):
        r = requests.post(GRAPHQL, json={"query": query, "variables": variables or {}}, headers=headers)
        if r.status_code == 200:
            data = r.json()
            # If there are errors *and* no usable data at all, then fail.
            # But if we have partial data (like user vs organization) let the caller decide.
            if "errors" in data and not data.get("data"):
                raise RuntimeError(f"GraphQL errors: {data['errors']}")
            return data["data"]
        elif r.status_code in (502, 503, 504, 403):
            time.sleep(BACKOFF * (attempt + 1))
            continue
        else:
            r.raise_for_status()
    raise RuntimeError("GitHub API failed after retries.")


def get_project_id(owner: str, number: int) -> Tuple[str, Dict[str, Dict]]:
    q = """
    query($owner:String!, $number:Int!) {
      organization(login:$owner) {
        projectV2(number:$number) {
          id
          fields(first:100) {
            nodes {
              ... on ProjectV2FieldCommon {
                id
                name
                dataType
              }
              ... on ProjectV2SingleSelectField {
                id
                name
                dataType
                options { id name }
              }
            }
          }
        }
      }
      user(login:$owner) {
        projectV2(number:$number) {
          id
          fields(first:100) {
            nodes {
              ... on ProjectV2FieldCommon {
                id
                name
                dataType
              }
              ... on ProjectV2SingleSelectField {
                id
                name
                dataType
                options { id name }
              }
            }
          }
        }
      }
    }
    """
    d = gh(q, {"owner": owner, "number": number})
    org = d.get("organization") or {}
    usr = d.get("user") or {}

    node = org.get("projectV2") or usr.get("projectV2")
    if not node:
        raise ValueError(f"Project {owner} #{number} not found or access denied.")

    fields_by_name: Dict[str, Dict] = {}
    for f in node["fields"]["nodes"]:
        fields_by_name[f["name"]] = f
    return node["id"], fields_by_name



def list_project_items(project_id: str) -> List[Dict]:
    items = []
    after = None
    q = """
    query($id:ID!, $after:String) {
      node(id:$id) {
        ... on ProjectV2 {
          items(first:100, after:$after) {
            pageInfo { hasNextPage endCursor }
            nodes {
              id
              type
              content {
                __typename
                ... on Issue {
                  id
                  title
                  body
                  url
                  number
                  repository { id nameWithOwner }
                }
                ... on PullRequest {
                  id
                  title
                  url
                  number
                  repository { id nameWithOwner }
                }
              }
              fieldValues(first:100) {
                nodes {
                  __typename
                  ... on ProjectV2ItemFieldTextValue {
                    id
                    text
                    field { ... on ProjectV2FieldCommon { id name dataType } }
                  }
                  ... on ProjectV2ItemFieldSingleSelectValue {
                    id
                    name
                    field { ... on ProjectV2FieldCommon { id name dataType } }
                  }
                  ... on ProjectV2ItemFieldNumberValue {
                    id
                    number
                    field { ... on ProjectV2FieldCommon { id name dataType } }
                  }
                  ... on ProjectV2ItemFieldDateValue {
                    id
                    date
                    field { ... on ProjectV2FieldCommon { id name dataType } }
                  }
                }
              }
            }
          }
        }
      }
    }
    """
    while True:
        d = gh(q, {"id": project_id, "after": after})
        page = d["node"]["items"]
        for n in page["nodes"]:
            if n["type"] == "DRAFT_ISSUE":
                di = fetch_draft_issue(n["id"])
                n["draftIssue"] = di
            items.append(n)
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    return items


def fetch_draft_issue(item_id: str) -> Dict:
    q = """
    query($itemId:ID!) {
      node(id:$itemId) {
        ... on ProjectV2Item {
          id
          content {
            __typename
            ... on DraftIssue {
              id
              title
              body
            }
          }
        }
      }
    }
    """
    d = gh(q, {"itemId": item_id})
    node = d["node"] or {}
    content = node.get("content") or {}
    if content.get("__typename") == "DraftIssue":
        return {
            "id": content.get("id"),
            "title": content.get("title"),
            "body": content.get("body"),
        }
    return {}




def add_issue_to_project(project_id: str, content_id: str) -> str:
    m = """
    mutation($projectId:ID!, $contentId:ID!) {
      addProjectV2ItemById(input:{projectId:$projectId, contentId:$contentId}) {
        item { id }
      }
    }
    """
    d = gh(m, {"projectId": project_id, "contentId": content_id})
    return d["addProjectV2ItemById"]["item"]["id"]


def create_draft_issue(project_id: str, title: str, body: str) -> str:
    m = """
    mutation($projectId:ID!, $title:String!, $body:String) {
      addProjectV2DraftIssue(input:{projectId:$projectId, title:$title, body:$body}) {
        projectItem { id }
      }
    }
    """
    d = gh(m, {"projectId": project_id, "title": title, "body": body})
    return d["addProjectV2DraftIssue"]["projectItem"]["id"]


def update_field_value(project_id: str, item_id: str, field_id: str, value: Dict) -> None:
    m = """
    mutation($projectId:ID!, $itemId:ID!, $fieldId:ID!, $value:ProjectV2FieldValue!) {
      updateProjectV2ItemFieldValue(input:{
        projectId:$projectId,
        itemId:$itemId,
        fieldId:$fieldId,
        value:$value
      }) {
        projectV2Item { id }
      }
    }
    """
    gh(m, {"projectId": project_id, "itemId": item_id, "fieldId": field_id, "value": value})


def create_issue_via_rest(repo: str, title: str, body: str) -> str:
    token = GITHUB_TOKEN
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json"
    }
    url = f"https://api.github.com/repos/{repo}/issues"
    r = requests.post(url, json={"title": title, "body": body}, headers=headers)
    r.raise_for_status()
    issue = r.json()
    q = """
    query($owner:String!, $repo:String!, $number:Int!) {
      repository(owner:$owner, name:$repo) {
        issue(number:$number) { id }
      }
    }
    """
    owner, name = repo.split("/", 1)
    d = gh(q, {"owner": owner, "repo": name, "number": issue["number"]})
    return d["repository"]["issue"]["id"]


def map_and_copy_fields(src_item: Dict, dst_project_fields: Dict[str, Dict], dst_project_id: str, dst_item_id: str):
    for fv in src_item.get("fieldValues", {}).get("nodes", []):
        fcommon = fv.get("field")
        if not fcommon:
            continue
        fname = fcommon.get("name")
        if not fname or fname not in dst_project_fields:
            continue
        dst_field = dst_project_fields[fname]
        dtype = dst_field.get("dataType")
        try:
            if fv["__typename"] == "ProjectV2ItemFieldTextValue" and dtype == "TEXT":
                from_val = fv.get("text") or ""
                update_field_value(dst_project_id, dst_item_id, dst_field["id"], {"text": from_val})
            elif fv["__typename"] == "ProjectV2ItemFieldNumberValue" and dtype == "NUMBER":
                num = fv.get("number")
                if num is not None:
                    update_field_value(dst_project_id, dst_item_id, dst_field["id"], {"number": float(num)})
            elif fv["__typename"] == "ProjectV2ItemFieldDateValue" and dtype == "DATE":
                date = fv.get("date")
                if date:
                    update_field_value(dst_project_id, dst_item_id, dst_field["id"], {"date": date})
            elif fv["__typename"] == "ProjectV2ItemFieldSingleSelectValue" and dtype == "SINGLE_SELECT":
                src_opt_name = fv.get("name")
                dst_opts = {o["name"]: o["id"] for o in (dst_field.get("options") or [])}
                if src_opt_name in dst_opts:
                    update_field_value(dst_project_id, dst_item_id, dst_field["id"], {"singleSelectOptionId": dst_opts[src_opt_name]})
        except Exception as e:
            print(f"Warning: failed to copy field '{fname}': {e}", file=sys.stderr)


def main():
    if not GITHUB_TOKEN or GITHUB_TOKEN.endswith("your_token_here"):
        print("Please set GITHUB_TOKEN env var or edit the script with a valid token.", file=sys.stderr)
        sys.exit(1)

    print("Resolving source and destination projects...")
    src_project_id, _ = get_project_id(SRC_OWNER, SRC_PROJECT_NUMBER)
    dst_project_id, dst_fields = get_project_id(DST_OWNER, DST_PROJECT_NUMBER)

    print(f"Source project id: {src_project_id}")
    print(f"Dest   project id: {dst_project_id}")

    print("Listing source project items...")
    items = list_project_items(src_project_id)
    print(f"Found {len(items)} items.")

    created = 0
    linked = 0

    for item in items:
        t = item["type"]
        if t == "DRAFT_ISSUE":
            di = item.get("draftIssue") or {}
            title = di.get("title") or "(no title)"
            body = di.get("body") or ""
            new_item_id = create_draft_issue(dst_project_id, title, body)
            map_and_copy_fields(item, dst_fields, dst_project_id, new_item_id)
            created += 1
            print(f"Draft issue copied: {title}")
        else:
            content = item.get("content") or {}
            ctype = content.get("__typename")
            if ctype == "Issue":
                if DUPLICATE_ISSUES:
                    issue_id = create_issue_via_rest(DEST_REPO, content.get("title") or "(no title)", content.get("body") or "")
                    new_item = add_issue_to_project(dst_project_id, issue_id)
                else:
                    new_item = add_issue_to_project(dst_project_id, content["id"])
                map_and_copy_fields(item, dst_fields, dst_project_id, new_item)
                linked += 1
                print(f"Issue linked/copied: {content.get('title')}")
            elif ctype == "PullRequest":
                new_item = add_issue_to_project(dst_project_id, content["id"])
                map_and_copy_fields(item, dst_fields, dst_project_id, new_item)
                linked += 1
                print(f"PR linked: {content.get('title')}")
            else:
                print(f"Skipped unsupported item type: {ctype}")

    print(f"Done. Drafts created: {created}, Items linked/copied: {linked}")


if __name__ == "__main__":
    main()
