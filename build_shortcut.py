#!/usr/bin/env python3
import os
import plistlib
import subprocess
import sys

BACKEND = os.environ.get("VIDEODL_BACKEND", "http://YOUR_TAILSCALE_IP:8787/dl")
TOKEN = os.environ.get("VIDEODL_TOKEN", "YOUR_TOKEN")

A = subprocess.check_output(["uuidgen"]).decode().strip()  # detect.link output
B = subprocess.check_output(["uuidgen"]).decode().strip()  # download output


def var(uuid, name):
    return {
        "WFSerializationType": "WFTextTokenAttachment",
        "Value": {"Type": "ActionOutput", "OutputUUID": uuid, "OutputName": name},
    }


def txt(s):
    return {
        "WFSerializationType": "WFTextTokenString",
        "Value": {"string": s, "attachmentsByRange": {}},
    }


def txt_var(uuid, name):
    return {
        "WFSerializationType": "WFTextTokenString",
        "Value": {
            "string": "￼",
            "attachmentsByRange": {
                "{0, 1}": {"Type": "ActionOutput", "OutputUUID": uuid, "OutputName": name}
            },
        },
    }


def dict_field(items):
    return {
        "WFSerializationType": "WFDictionaryFieldValue",
        "Value": {"WFDictionaryFieldValueItems": items},
    }


actions = [
    {
        "WFWorkflowActionIdentifier": "is.workflow.actions.detect.link",
        "WFWorkflowActionParameters": {
            "UUID": A,
            "WFInput": {
                "WFSerializationType": "WFTextTokenAttachment",
                "Value": {"Type": "ExtensionInput"},
            },
        },
    },
    {
        "WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
        "WFWorkflowActionParameters": {
            "UUID": B,
            "WFURL": BACKEND,
            "WFHTTPMethod": "POST",
            "WFHTTPHeaders": dict_field([
                {
                    "WFItemType": 0,
                    "WFKey": txt("X-Token"),
                    "WFValue": txt(TOKEN),
                }
            ]),
            "WFHTTPBodyType": "JSON",
            "WFJSONValues": dict_field([
                {
                    "WFItemType": 0,
                    "WFKey": txt("url"),
                    "WFValue": txt_var(A, "URLs"),
                }
            ]),
        },
    },
    {
        "WFWorkflowActionIdentifier": "is.workflow.actions.savetocameraroll",
        "WFWorkflowActionParameters": {"WFInput": var(B, "Contents of URL")},
    },
]

workflow = {
    "WFWorkflowClientVersion": "2607.0.2",
    "WFWorkflowMinimumClientVersion": 900,
    "WFWorkflowMinimumClientVersionString": "900",
    "WFWorkflowIcon": {
        "WFWorkflowIconStartColor": 4292093695,
        "WFWorkflowIconGlyphNumber": 61440,
    },
    "WFWorkflowImportQuestions": [],
    "WFWorkflowTypes": ["ActionExtension"],
    "WFWorkflowInputContentItemClasses": [
        "WFURLContentItem",
        "WFSafariWebPageContentItem",
        "WFStringContentItem",
        "WFArticleContentItem",
        "WFRichTextContentItem",
    ],
    "WFWorkflowHasShortcutInputVariables": True,
    "WFWorkflowNoInputBehavior": {
        "Name": "GetClipboard",
        "Parameters": {"WFNoInputSurface": "GetClipboard"},
    },
    "WFQuickActionSurfaces": [],
    "WFWorkflowActions": actions,
}

out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/videodl/DownloadVideo.plist"
with open(out, "wb") as fh:
    plistlib.dump(workflow, fh)
print(out)
