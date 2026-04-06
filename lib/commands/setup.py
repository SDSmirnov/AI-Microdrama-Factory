"""Setup commands: init, styles, casting, refs."""
import logging
import sys
from pathlib import Path

from lib.commands.common import _make_anchor_llm, _make_llm, _make_vision_llm
from lib.core.project import QA_JUDGE_MODEL, QA_REASONING_EFFORT, Project, load_project
from lib.core.prompts import world_anchor
from lib.core.source_reader import read_source
from lib.studio.bible.source_text import CHUNK_CHARS
from lib.studio.bible.archivist import GLEANINGS, SYSTEM_PROMPT, build_bible
from lib.studio.bible.bible_query import chapter_window, load_bible, foreshadowed
from lib.studio.artist.catalog import auto_cast_characters
from lib.studio.artist.room_detail import detail_room_refs
from lib.studio.artist.room_views import remake_room_refs, create_zoom_view, crop_zoom_view
from lib.studio.artist.ref_render import render_character_refs
from lib.studio.bible.spirit import write_spirit
from lib.studio.qa.room_critic import ROOM_QA_PASS_THRESHOLD
from lib.studio.geometry.rooms.room_qa import VIEW_SCOPES, run_room_views
from lib.studio.bible.stylist import analyze_novel, generate_custom_prompts, CUSTOM_DIR, analyze_anchor, with_anchor
from lib.studio.casting.bible_casting import cast_from_bible
from lib.studio.geometry.rooms.room_plan import run_room_plans
from lib.studio.geometry.rooms.room_sketch import render_sketches
from lib.studio.geometry.rooms.shape_classifier import ensure_project_shapes
from lib.studio.geometry.views.view_catalog import ZOOM_VIEWS
from lib.studio.refs.ref_store import load_character_refs

logger = logging.getLogger(__name__)


def cmd_init(args):
    project = Project()
    project.ensure_dirs()
    errors = project.validate_env(llm_type=args.llm)
    if errors:
        for e in errors:
            logger.error(f"  ❌ {e}")
        sys.exit(1)
    logger.info("✅ Init OK — all directories created, env vars validated.")
    logger.info(f"  text_model:  {project.text_model}")
    logger.info(f"  image_model: {project.image_model}")
    logger.info(f"  max_workers: {project.max_workers}")


def cmd_spirit(args):
    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    text = '\n\n'.join(read_source(f).strip() for f in args.texts)
    write_spirit(text, llm, CUSTOM_DIR)


def cmd_styles(args):
    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    text = read_source(args.novel)
    if args.anchor_only:
        path = CUSTOM_DIR / 'setting.md'
        if not path.exists():
            logger.error(f"❌ {path} missing: run `make styles` first")
            sys.exit(1)
        if not (anchor := analyze_anchor(text, llm)):
            logger.error("❌ no usable world anchor in the reply")
            sys.exit(1)
        path.write_text(with_anchor(path.read_text(encoding='utf-8'), anchor), encoding='utf-8')
        logger.info(f"🌍 {anchor['analog']} → {path} (re-run `make bible`: its prompts read the anchor)")
        return
    novel_data = analyze_novel(text, llm)
    if not novel_data:
        logger.error("❌ Failed to analyze novel")
        sys.exit(1)
    logger.info("\n📊 Novel metadata:")
    logger.info(f"  Genre: {', '.join(novel_data.get('genre', []))}")
    logger.info(f"  POV:   {novel_data.get('pov', 'N/A')}")
    logger.info(f"  Lead:  {novel_data.get('main_character', {}).get('name', 'N/A')}")
    generate_custom_prompts(novel_data, args.style, llm)
    logger.info(f"\n🎬 Done. Run: make casting NOVEL={args.novel}")


def cmd_casting(args):
    """The story bible plans the refs when it has the chapter (or --all); else casting reads the text."""
    project, prompts, config = load_project(style=args.style)
    if not (args.all or args.novel):
        logger.error("❌ casting needs a novel file or --all")
        sys.exit(1)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    bible = load_bible(project.bible_dir)
    chapter = None if args.all else Path(args.novel).stem
    if bible and (chapter is None or chapter_window(bible, chapter) is not None):
        if not config.get('reference_characters', {}).get('enabled', True):
            logger.info("ℹ️  Casting disabled in config")
            return
        s = cast_from_bible(bible, chapter, prompts, llm, project, update=not args.no_update)
        logger.info(f"\n✅ Bible casting: {len(s['written'])} written, {s['current']} current, "
                    f"{len(s['linked'])} linked, {len(s['failed'])} failed, {len(s['orphans'])} orphan(s). "
                    f"Reference JSONs in {project.ref_dir}/")
        if s['failed']:
            logger.error(f"❌ No entry returned for: {', '.join(s['failed'])}. Re-run casting to retry them.")
            sys.exit(2)
        return
    if args.all:
        logger.error(f"❌ --all needs a story bible ({project.bible_dir}/story_bible.json): run `make bible`")
        sys.exit(1)
    if bible:
        logger.warning(f"  ⚠️  story bible has no chapter {chapter!r} — casting from the text")
    text = read_source(args.novel)
    auto_cast_characters(text, prompts, config, llm, project)
    logger.info(f"\n✅ Done. Reference JSONs in {project.ref_dir}/")


def cmd_bible(args):
    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=SYSTEM_PROMPT)  # not the screenplay's film-making rules
    if not (world := world_anchor(prompts.get('setting', ''))):
        logger.warning("  ⚠️  setting.md has no real-world anchor: the bible reads without an era guard "
                       "(make styles ANCHOR_ONLY=1 adds one)")
    paths = [Path(p) for p in args.chapters]
    if missing := [str(p) for p in paths if not p.is_file()]:
        logger.error(f"❌ Missing chapter files: {', '.join(missing)}")
        sys.exit(1)
    bible, failed = build_bible(paths, llm, project.bible_dir, project.max_workers, force=args.force,
                                chunk_chars=args.chunk_chars, gleanings=args.gleanings, world=world,
                                complexes=config.get('complexes'), guide=prompts.get('archivist_guide', '').strip(),
                                canon=prompts.get('canon', ''))
    rank = {p['id']: i for i, p in enumerate(bible['periods'])}
    entities = bible['entities'].values()
    early = sum(len(foreshadowed(e, rank)) for e in entities)
    variants = sum(len(e.get('variants') or []) for e in entities)
    clashes = sum(len(e.get('conflicts') or []) for e in entities)
    raw = [e['ref_name'] for e in entities if e.get('consolidated') is False]
    logger.info(f"\n✅ Bible: {len(bible['entities'])} entities over {len(bible['periods'])} story period(s), "
                f"{early} feature(s) drawn before first named, {variants} variant(s), {clashes} conflict(s). "
                f"Review {project.bible_dir}/story_bible.md")
    if failed or raw:
        logger.error(f"❌ Incomplete: chapters {failed or '-'}, unconsolidated {raw or '-'}. Re-run (cached calls are kept).")
        sys.exit(2)


def cmd_detail_rooms(args):
    project, prompts, _ = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    text = read_source(args.novel)
    remake_room_refs(llm, project)  # every view exists before it is detailed
    if failed := detail_room_refs(text, llm, project, force=args.force, views=getattr(args, 'views', 'all')):
        logger.error(f"❌ {len(failed)} room(s) not detailed: {', '.join(failed)}. Re-run: detailed rooms are kept.")
        sys.exit(2)
    logger.info(f"\n✅ Done. Enriched room descriptions in {project.ref_dir}/")


def cmd_refs(args):
    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    render_character_refs(prompts, config, llm, project,
                          no_rooms=getattr(args, 'no_rooms', False),
                          types={t.strip() for t in (getattr(args, 'types', '') or '').split(',')
                                 if t.strip()} or None,
                          judge=_make_vision_llm(args.llm, project))
    logger.info(f"\n✅ Done. Reference PNGs in {project.ref_dir}/")


def cmd_room_plan(args):
    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    rooms = [r for r in (args.rooms or '').split(',') if r.strip()] or None
    s = run_room_plans(project, llm, config, rooms=rooms, force=args.force,
                       include_outdoor=not getattr(args, 'no_outdoor', False))
    logger.info(f"\n✅ Plans: {len(s['planned'])} written ({len(s['with_issues'])} with issues), "
                f"{len(s['skipped'])} kept, {len(s['failed'])} failed. Review *.plan.png in {project.ref_dir}/")
    if s['failed']:
        sys.exit(2)


def cmd_room_views(args):
    project, prompts, config = load_project(style=args.style)
    # Renders and QA share one backend (image_model is unchanged); anchors keep the text model if it sees images.
    llm = _make_vision_llm(
        args.llm, project, system_prompt=prompts['screenplay'],
        model=QA_JUDGE_MODEL, reasoning_effort=QA_REASONING_EFFORT,
    )
    rooms = [r for r in (args.rooms or '').split(',') if r.strip()] or None
    summary = run_room_views(
        project,
        llm,
        config,
        rooms=rooms,
        use_sketches=not getattr(args, 'no_sketches', False),
        pass_threshold=args.pass_threshold,
        max_attempts=args.max_attempts,
        edit_attempts=args.edit_attempts,
        allow_unverified_vte=getattr(args, 'allow_unverified_vte', False),
        allow_unverified_vfe=getattr(args, 'allow_unverified_vfe', False),
        strict_truth=getattr(args, 'strict_truth', False),
        force=getattr(args, 'force', False),
        model=QA_JUDGE_MODEL,
        anchor_llm=_make_anchor_llm(args.llm, project, llm, system_prompt=prompts['screenplay']),
        views=getattr(args, 'views', 'all'),
    )
    if summary.get('failed_vfe'):
        logger.warning(
            f"  ⚠️  VFE failed description QA for: {', '.join(summary['failed_vfe'])}; "
            "their other views were not rendered. Fix the VFE or re-run with "
            "--allow-unverified-vfe."
        )
    passed = len(summary.get('passed_vte', []))
    failed = len(summary.get('failed_vte', []))
    logger.info(f"\n✅ Room views done: {passed} VTE passed, {failed} failed")
    if failed:
        logger.warning(
            "  ⚠️  Derived views for failed rooms were not rendered. "
            "Re-run with --allow-unverified-vte to override."
        )
    outdoor = summary.get('outdoor', {})
    if outdoor.get('locations'):
        logger.info(f"✅ Outdoor views done: {len(outdoor['locations']) - len(outdoor['failed'])} verified, "
                    f"{len(outdoor['failed'])} failed")
    if outdoor.get('failed'):
        errors = ', '.join(f"{b} ({outdoor['locations'][b].get('error')})" for b in outdoor['failed'])
        logger.warning(f"  ⚠️  Outdoor locations failed: {errors}. A failed View-Primary blocks its station views; "
                       "fix it or re-run with --allow-unverified-vfe.")
    # Stop the make chain: the screenplay would pick room views that were never rendered.
    blocked = (
        any(room.get('error') for room in summary.get('rooms', {}).values())
        or (failed and not getattr(args, 'allow_unverified_vte', False))
        or outdoor.get('failed')
    )
    if blocked:
        sys.exit(2)


def cmd_classify_shapes(args):

    project, prompts, config = load_project(style=args.style)
    load_character_refs(project)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    rooms = {r.strip() for r in (args.rooms or '').split(',') if r.strip()} or None
    updated = ensure_project_shapes(project, llm, room_filter=rooms, force=args.force)
    logger.info(f"✅ Classified shapes for {updated} anchored place(s) in {project.ref_dir}/")
    if args.sketches:
        rendered = render_sketches(project, config, room_filter=rooms)
        logger.info(f"✅ Re-rendered {len(rendered)} sketch(es)")


def cmd_zoom_view(args):

    project, _prompts, config = load_project(style=args.style)
    load_character_refs(project)
    base = args.place.strip()
    valid_parents = list(dict.fromkeys(ZOOM_VIEWS.values()))
    raw_views = (args.views or '').strip()
    if not raw_views or raw_views.lower() == 'all':
        parents = valid_parents
    else:
        parents = [v.strip() for v in raw_views.split(',') if v.strip()]
    unknown = [p for p in parents if p not in valid_parents]
    if unknown:
        logger.error(f"❌ Unknown outdoor parent view(s): {', '.join(unknown)} (valid: {', '.join(valid_parents)})")
        sys.exit(2)

    created = []
    cropped = []
    for parent_suffix in parents:
        if path := create_zoom_view(project, base, parent_suffix, force=args.force):
            created.append(path)
            if args.crop_only and (png := crop_zoom_view(project, base, parent_suffix, force=args.force)):
                cropped.append(png)
    if not created:
        logger.error(f"❌ No zoom views created for {base}.")
        sys.exit(2)

    if not args.no_sketches:
        try:
            render_sketches(project, config, room_filter={base})
        except Exception as exc:
            logger.warning(f"  ⚠️  Zoomed sketch rendering failed ({exc}); zoom view still usable from parent crop")

    if args.crop_only:
        logger.info(f"\n✅ Zoom-2x views ready (deterministic crop): {len(cropped)}/{len(created)} PNG(s) in {project.ref_dir}/")
    else:
        logger.info(
            f"\n✅ Created {len(created)} Zoom-2x view JSON(s) in {project.ref_dir}/. "
            f"Render & QA with: make room-views ROOMS={base}"
        )


def register(sub):
    sub.add_parser('init', help='Validate env and create directories').set_defaults(func=cmd_init)

    p = sub.add_parser('classify-shapes',
                       help='Batch-classify anchor categories via LLM and synthesize compound 3D custom_shape JSONs')
    p.add_argument('--rooms', default=None, help='Comma-separated room/outdoor base names (default: all)')
    p.add_argument('--force', action='store_true', help='Ignore .shape_cache and re-classify all objects')
    p.add_argument('--sketches', action='store_true', help='Re-render 3D room sketches immediately after classifying')
    p.set_defaults(func=cmd_classify_shapes)

    p = sub.add_parser('styles', help='Generate custom_prompts/ for a style')
    p.add_argument('novel', help='Novel text file')
    p.add_argument('--anchor-only', action='store_true',
                   help="Only (re)write setting.md's real-world anchor; the rest of custom_prompts/ stays")
    p.set_defaults(func=cmd_styles)

    p = sub.add_parser('spirit', help='Read the whole novel and write custom_prompts/screenwriter_guide.md and '
                                      'archivist_guide.md: what this story depends on (overwrites them)')
    p.add_argument('texts', nargs='+', help='The whole novel: one file, or its parts in story order')
    p.set_defaults(func=cmd_spirit)

    p = sub.add_parser('casting', help='Save reference JSONs: planned from the story bible when it has the chapter, '
                                       'else identified from the text')
    p.add_argument('novel', nargs='?', help='Novel text file (its stem is the bible chapter id)')
    p.add_argument('--all', action='store_true', help='Bible casting for every chapter (needs the bible)')
    p.add_argument('--no-update', action='store_true',
                   help='Keep refs written from an older bible (or before it) as they are; only link them')
    p.set_defaults(func=cmd_casting)

    p = sub.add_parser('bible', help='Whole-book story bible: chunked multi-pass collector → entities, features, variants by story time')
    p.add_argument('chapters', nargs='+', help='Chapter files in story order (their stems are chapter ids)')
    p.add_argument('--force', action='store_true', help='Ignore cached LLM calls')
    p.add_argument('--chunk-chars', type=int, default=CHUNK_CHARS,
                   help=f'Chunk size in characters, paragraph-aligned (default: {CHUNK_CHARS})')
    p.add_argument('--gleanings', type=int, default=GLEANINGS,
                   help=f'Max "what did you miss" re-reads per chunk (default: {GLEANINGS})')
    p.set_defaults(func=cmd_bible)

    p = sub.add_parser(
        'detail-rooms',
        help='Enrich room ref visual_desc with named furniture, equipment, and per-character anchors; '
             'a street with its facades along each side',
    )
    p.add_argument('novel', help='Novel text file')
    p.add_argument('--force', action='store_true', help='Re-process rooms already marked details_applied')
    p.add_argument('--views', choices=VIEW_SCOPES, default='all',
                   help="Views to detail: all, truth (VFE, VTE and outdoor View-Primary: what room-plan and the screenplay need) or used "
                        "(truth plus those the panels' location_references name)")
    p.set_defaults(func=cmd_detail_rooms)

    p = sub.add_parser('refs', help='Render missing character reference portraits from existing JSONs')
    p.add_argument('--no-rooms', action='store_true',
                   help='Skip Room and Outdoor views (rendered and QA-gated by room-views)')
    p.add_argument('--types', default='',
                   help='Comma-separated ref types to render, e.g. Outdoor,Vehicle (default: all)')
    p.set_defaults(func=cmd_refs)

    p = sub.add_parser(
        'room-plan',
        help='Floor plan first: write checked View-From-Entrance anchors from the description before any render (+ *.plan.png)',
    )
    p.add_argument('--rooms', default=None, help='Comma-separated room base names (default: all)')
    p.add_argument('--force', action='store_true', help='Re-plan rooms that already have anchor_points')
    p.add_argument('--no-outdoor', action='store_true',
                   help='Plan interior Rooms only; leave Outdoor anchors to room-views')
    p.set_defaults(func=cmd_room_plan)

    p = sub.add_parser(
        'room-views',
        help='Truth-aware room and outdoor chains: VFE → VTE QA → anchors/sketch → derived views + QA; outdoor View-Primary QA → anchors/station sketches → three station views + QA',
    )
    p.add_argument('--rooms', default=None,
                   help='Comma-separated room or outdoor base names to process (default: all)')
    p.add_argument('--no-sketches', action='store_true',
                   help='Skip 3D sketches; derived views use VFE + VTE only')
    p.add_argument('--force', action='store_true',
                   help='Re-render VFE/VTE/derived views even when PNGs exist')
    p.add_argument('--allow-unverified-vte', action='store_true',
                   help='Render derived views even when the VTE did not pass QA')
    p.add_argument('--allow-unverified-vfe', action='store_true',
                   help='Build VTE/derived views (outdoor: station views) even when the VFE (outdoor: View-Primary) failed description QA')
    p.add_argument('--strict-truth', action='store_true',
                   help='Block VTE/anchors/derived views when a truth view finishes as accepted (<9/10) instead of passed')
    p.add_argument('--pass-threshold', type=int, default=ROOM_QA_PASS_THRESHOLD,
                   help=f'Overall score required to accept a view (default: {ROOM_QA_PASS_THRESHOLD})')
    p.add_argument('--max-attempts', type=int, default=3,
                   help='Max QA attempts per view (default: 3)')
    p.add_argument('--edit-attempts', type=int, default=1,
                   help='Max targeted edits per QA attempt (default: 1)')
    p.add_argument('--views', choices=VIEW_SCOPES, default='all',
                   help='Derived views to render: all, truth (none: before the screenplay) or used (those panels name)')
    p.set_defaults(func=cmd_room_views)

    p = sub.add_parser(
        'zoom-view',
        help='Create optional on-demand 2× telephoto zoom view(s) for an outdoor location (never auto-created)',
    )
    p.add_argument('place', help='Outdoor location base name (e.g. Gladiatorials-Arena)')
    p.add_argument('--views', default='all',
                   help='Comma-separated parent view suffixes (e.g. View-Ortho-Primary,View-Primary-Ortho-Wide) or all')
    p.add_argument('--crop-only', action='store_true',
                   help='Write the deterministic 2× centre-crop PNG from the parent view immediately (no image-model call)')
    p.add_argument('--no-sketches', action='store_true', help='Skip rendering zoomed 3D layout sketches')
    p.add_argument('--force', action='store_true', help='Overwrite existing zoom-view JSON/PNG')
    p.set_defaults(func=cmd_zoom_view)
