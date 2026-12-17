# Catalogue API

The catalogue API is read-only. It returns weapons and their information from
`backend/catalogue.db`, applying the evidence rules in
[database-design.md](database-design.md). Nothing is ever written to the
database by these endpoints.

Start the backend as described in the [README](../README.md). The interactive
docs at `http://127.0.0.1:8000/docs` list the same endpoints.

## Endpoints

| Endpoint | Returns |
|---|---|
| `GET /catalogue/weapons` | Confirmed weapons, each with its name, category and main image |
| `GET /catalogue/weapons/{weapon_id}` | One confirmed weapon, adding its admission evidence, base ratings, images and attachments |
| `GET /catalogue/categories` | Categories whose names are verified for the request |
| `GET /catalogue/versions` | Game versions whose labels are verified |
| `GET /catalogue/platforms` | Platforms whose names are verified |

Every list endpoint returns `[]` when there is nothing to show, including when
the catalogue is empty.

## Query parameters

| Parameter | Used by | Meaning |
|---|---|---|
| `version_id` | weapons, weapon detail, categories | Only use evidence that applies to this game version. It must be an id from `GET /catalogue/versions`. |
| `platform_id` | weapons, weapon detail, categories | Only use evidence that applies to this platform. It must be an id from `GET /catalogue/platforms`. |
| `search` | weapons | Part of a verified weapon name, 1 to 100 characters, ignoring case. Weapons whose name is unavailable are never matched. |
| `category_id` | weapons | Only weapons verified to be in this category. It must be an id from `GET /catalogue/categories` for the same request. |

When `version_id` or `platform_id` is left out, evidence of any scope can be
used, so values may vary between versions. When one is given, evidence whose
scope is `unknown` in that dimension is not used, and `specific` evidence is
used only when it matches. See "Applying scope" in the design.

## Errors

| Status | When |
|---|---|
| `404` | `weapon_id` is not a confirmed weapon for the request. Unconfirmed weapons are treated as not found. |
| `422` | A parameter has the wrong type, `search` is empty or too long, or `version_id`, `platform_id` or `category_id` is not a verified id. |
| `503` | The database has not been created. Run `python -m app.db.initialise`. |

Errors use FastAPI's usual shape, for example:

```json
{ "detail": "No verified game version has id 99." }
```

## Browser access (CORS)

Browsers may call the API only from the local Vite development addresses
`http://127.0.0.1:5173` and `http://localhost:5173`. They may send `GET`
requests, and `POST` requests with a `Content-Type` header for
[build evaluation](builds-api.md). These are set in `LOCAL_FRONTEND_ORIGINS`
in `backend/app/main.py`.

## Which weapons are included

A weapon is included only when its appearance evidence and its base-weapon
evidence are each either verified for the request or approved MetaForge
community information (see
[Community-sourced information](database-design.md#community-sourced-information)).
Its `verification` is `"verified"` only when both are verified, and
`"community"` otherwise. Once included, it stays listed even when its name,
category, image or ratings are unavailable.

## Verification states

Weapons, names, categories and base ratings expose `verification`. The
frontend credits MetaForge in the footer and keeps source and verification
details expandable rather than repeating badges beside individual values.

| `verification` | Shown as |
|---|---|
| `"verified"` | "Verified in-game" |
| `"community"` | "Community sourced — MetaForge" |
| `null` | Data unavailable (`available` is `false`) |

Verified evidence always takes precedence over community evidence, and
rejected evidence is never used. A community rating keeps its displayed text
but has `numeric_value` and `scale_id` set to `null` and `scale_verified`
set to `false`. This prevents use in attachment calculations. The
[comparison endpoint](builds-api.md#compare-two-builds) checks imported
base values separately against documented community scales. Base
ratings also have `stat_verification`, attachments have `name_verification`,
and categories from `GET /catalogue/categories` have `verification`.

## Unavailable information

Anything that may be unavailable has this shape:

```json
{
  "available": false,
  "value": null,
  "reason": "Not yet reviewed",
  "evidence": []
}
```

When `available` is `true`, `reason` is `null` and `evidence` lists the
sources supporting the value: verified sources, or the unrejected MetaForge
sources for a community value. When
verified sources that apply to the request disagree, `evidence` lists all of
them so they can be investigated. When the reason is `Broader claim disputed;
awaiting review`, it lists the disputed claim's sources that apply to the
request.

| Reason | Meaning |
|---|---|
| `No evidence recorded` | Nothing has been recorded |
| `No evidence for the requested version or platform` | Evidence exists, but none applies to the request |
| `Not yet reviewed` | Applicable evidence has never been reviewed |
| `Reviewed, not confirmed` | Applicable evidence was reviewed, and the review was inconclusive |
| `Recorded evidence was rejected` | All applicable evidence was rejected |
| `Conflicting verified evidence` | A version and platform were both requested, and verified sources give different values |
| `Values vary or conflict` | No full version and platform was requested, and verified sources give different values |
| `Broader claim disputed; awaiting review` | The only applicable claim is disputed by another verified claim for another version or platform, and has not been reviewed again |
| `Unverified sources disagree` | No verified claim applies, and a MetaForge claim disagrees with another unrejected, unverified claim. All of them are listed. |
| `Category name not verified or community sourced for the requested version or platform` | The weapon's category membership is available, but the category's name is not |
| `No main image recorded` | The weapon has no main image |
| `Image not cleared for display` | The main image lacks verified permission or verified image evidence for the request |

The frontend shows these as **Data unavailable**, with the reason.

## Evidence sources

Each item in an `evidence` list has this shape:

```json
{
  "evidence_id": 0,
  "source_name": "<source name>",
  "source_url": "<source URL>",
  "source_type": "official_rockstar",
  "version_scope": "specific",
  "game_version": "<version label>",
  "platform_scope": "unknown",
  "platform": null,
  "game_context": null,
  "notes": null,
  "current_review": {
    "review_status": "verified",
    "date_checked": "YYYY-MM-DD",
    "notes": null
  }
}
```

`game_version` and `platform` are labels, given only when the scope is
`specific`. `current_review` is `null` when the evidence has never been
reviewed, as for imported MetaForge claims; the frontend shows this as "Not
independently verified". Its `review_status` is `verified` or `inconclusive`.

## Example responses

These examples show the structure only. The values in angle brackets are
placeholders, not GTA 6 information.

### `GET /catalogue/versions`

`GET /catalogue/platforms` and `GET /catalogue/categories` have the same shape,
with `name` instead of `label`.

```json
[
  { "id": 0, "label": "<version label>", "evidence": [ "<evidence source>" ] }
]
```

### `GET /catalogue/weapons`

```json
[
  {
    "id": 0,
    "name": {
      "available": true,
      "value": "<weapon name>",
      "reason": null,
      "evidence": [ "<evidence source>" ]
    },
    "category": {
      "available": true,
      "value": { "id": 0, "name": "<category name>" },
      "reason": null,
      "evidence": [ "<evidence source>" ]
    },
    "main_image": {
      "available": false,
      "value": null,
      "reason": "No main image recorded"
    }
  }
]
```

### `GET /catalogue/weapons/{weapon_id}`

The detail contains everything in the summary, plus the fields below.

```json
{
  "id": 0,
  "name": "<as in the summary>",
  "category": "<as in the summary>",
  "main_image": "<as in the summary>",
  "appearance_evidence": [ "<evidence source>" ],
  "base_weapon_evidence": [ "<evidence source>" ],
  "base_ratings": [
    {
      "stat_id": 0,
      "stat_name": "<stat name>",
      "available": true,
      "value": {
        "presentation": "value",
        "display_text": "<exact text shown in game>",
        "display_value": "<exact text shown in game>",
        "numeric_value": "<number, as text>",
        "scale_id": 0,
        "numbers_and_scales_agree": true,
        "scale_verified": false,
        "scale_description": null
      },
      "reason": null,
      "evidence": [ "<evidence source>" ]
    }
  ],
  "images": [
    {
      "id": 0,
      "asset_ref": "<path to the image file>",
      "image_type": "artwork",
      "is_main": true,
      "attribution": "<credit line>",
      "attribution_verified": true,
      "permission_terms": "<summary of the usage terms>",
      "image_evidence": "<evidence source>",
      "permission_evidence": "<evidence source>"
    }
  ],
  "attachments": [
    {
      "attachment_id": 0,
      "name": "<attachment name>",
      "compatibility": "confirmed",
      "selectable": true,
      "reason": null,
      "name_evidence": [ "<evidence source>" ],
      "compatibility_evidence": [ "<evidence source>" ]
    }
  ]
}
```

## Base ratings

Every stat whose name is verified or community sourced for the request is
listed, so a weapon without a rating for that stat shows it as unavailable.
Stats whose names are neither are left out, because they cannot be named.

| `presentation` | `display_text` |
|---|---|
| `value` | The exact text shown in game |
| `bar` | `Shown as a bar in game; no number displayed` |
| `unavailable` | `Shown as unavailable in game` |

Bars are never turned into numbers. `numeric_value` is given only when the
game shows a number. A number can be displayed whenever its rating is
verified. Verified numerical comparisons and build calculations require that
`scale_verified` is `true`. Scale status belongs in rating details, but
disagreements remain visible beside the value.

Verified sources agree on a rating when they record the same presentation and
displayed text. A difference in scale, or a missing scale, does not hide an
agreed rating. When the agreeing sources record different numbers or scales,
`numbers_and_scales_agree` is `false`, and `numeric_value` and `scale_id` are `null`
because no scale is chosen between them. The displayed text is still shown,
but the rating cannot be compared numerically.

## Images

An image is included only when all of these are true:

- `usage_permission` is `allowed`.
- Its permission evidence is currently verified. Permission does not depend
  on the game version, so this evidence is not filtered by version or
  platform.
- Its image evidence is verified for the request.

`images` lists only images that can be displayed. When the main image cannot
be displayed, `main_image` is unavailable and no other image is used in its
place. `attribution_verified` is `true` only when the attribution's own
evidence is currently verified.

## Attachments

Only attachments recorded on their own, in a one-attachment set for the
weapon, are listed. A name must be verified or eligible as community
information. The list is in alphabetical order.

| `compatibility` | Eligible by compatibility | Meaning |
|---|---|---|
| `confirmed` | `true` | Verified as compatible |
| `community` | `true` | Reported compatible by MetaForge; not verified in game. No effects are applied when it is selected. |
| `incompatible` | `false` | Verified as not compatible. The reason is `Verified as not compatible`. |
| `unverified` | `false` | A compatible claim exists, but it has not been reviewed or the review was inconclusive |
| `unknown` | `false` | No applicable verified claim, or the reason is `Compatibility reviewed; not established` |
| `conflicting_evidence` | `false` | Verified sources disagree. The reason is one of the conflict reasons above. |

An imported MetaForge attachment also needs a category from the configured
snapshot before `selectable` is `true`. `category` is either `null` or an
object with `name`, `provider_slug`, `source_url`, and
`verification: "community"`. `selection_reason` explains a category block
separately from compatibility `reason`. `provider_note` is either `null` or
an object with MetaForge's weapon-specific effect `text` exactly as supplied,
`modification_slug`, `weapon_slug`, `source_url` and
`verification: "community"`. The text itself is never altered. When the build is
evaluated, numerical changes in it may produce a labelled community estimate
(see [builds-api.md](builds-api.md#community-estimates)). `null` means no
note was reported, not that the option has no effect. Notes and categories are only attached when
the request is not narrowed to a game version or platform, because the
snapshot has neither. A missing snapshot logs a warning
and leaves imported options without a category unselectable. A snapshot
that exists but is unreadable or structurally invalid returns `503` for
weapon details and build requests. Legacy non-MetaForge options with no
category keep their compatibility-based behavior.

A community finding other than `compatible` is not used, so the status stays
`unknown`. The [builds API](builds-api.md) checks category exclusivity before
assessing exact-set compatibility or effects.
