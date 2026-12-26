"""The images of a workspace while an import is read: those that are there, and those that are made now (docs/generic-regions.md,
"What always holds").

An image that is there stays as it is until the researcher asks for that image. A picture that is none yet has to say why it should
be one: not when an image holds the same or shows it. Where a picture takes the place of images, both sides are settled together
at the end (``settle``), so that the exchange is one step: an image leaves only when all of it is shown by others.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from .import_seen import Seen, called, called_after, in_words, joined_from, shown_in

type Part = tuple[str, int]  # a file, and the number of the picture in it
type Shown = tuple[str, str | None, list[str], int]  # why a picture is set aside, for whom by name and by key, and for how many
type Name = tuple[str, tuple[str, ...]]  # a folder, and a name in words


@dataclass(eq=False)
class Image:
    """An image. ``id``: of its row; None for one that is made in this reading."""
    name: str
    content: frozenset[Part]  # its files by what is in them, with its number in each
    seen: Seen | None = None  # None for one that did not come from the files of this import: only its content is known
    id: str | None = None
    way: str = ""
    lacks: int = 0  # planes of it that could not be read
    passing: bool = False  # and that for a reason of the moment
    colours: Sequence[Sequence[Any]] = ()  # number, id and how it was recognised
    asked: Literal["", "change", "back"] = ""  # the researcher wants its files arranged anew, or took back that it is used
    fixed: bool = False  # the researcher uses it beside what shows the same
    new: bool = False  # made since the reading was asked for
    gone: bool = False  # another one takes its place
    stays: bool = False  # it was to leave, and cannot
    out: bool = False  # it was to come, and cannot
    heirs: list[Image] = field(default_factory=list)  # that take its place
    takes: bool = False  # it takes the place of others: so it comes with the end of the reading

    @property
    def key(self) -> str | None:
        return self.seen.key if self.seen else None

    @property
    def leaves(self) -> bool:
        return (self.gone or bool(self.asked)) and not self.stays

    @property
    def is_in(self) -> bool:
        return not self.leaves and not self.out


class Images:
    def __init__(self, rows: Iterable[Mapping[str, Any]] = (), others: Iterable[Mapping[str, Any]] = (), use: frozenset[str] = frozenset()):
        """``rows``: the images of this import (told_of in the worker), with those that wait for the end of the reading; ``others``:
        the other ones of the workspace. ``use``: the keys of the pictures that the researcher uses although they were set aside."""
        self.use = use
        self.all = list[Image]()
        self._by_picture = dict[frozenset[Part], list[Image]]()
        self._by_part, self._by_content = dict[Part, list[Image]](), dict[Part, list[Image]]()
        self._by_mark, self._over = dict[str, list[Image]](), dict[str, list[Image]]()  # over: whose colours an image lays over each other
        self._by_key, self._folders = dict[str, list[Image]](), set[str]()
        self._by_home, self._back = dict[str, list[Image]](), dict[str, list[Image]]()
        # By what others may call them, by what they are called after, by how their names begin, and joined ones by the names of their tiles.
        self._called, self._after, self._begins, self._joined = (dict[Name, list[Image]]() for _ in range(4))
        waiting = list[Image]()
        for row in rows:
            seen = Seen.of_kept(row["made_of"])
            image = Image(row["name"], frozenset(seen.content), seen, row["id"], row["way"], row["lacks"], row["passing"], row["colours"], row["asked"],
                          seen.key in use, row["new"])
            self._known(image)
            if row["waits"]:
                waiting.append(image)
        for other in others:
            self._known(Image(other["name"], frozenset((digest, number) for digest, number in other["content"]), id=other["id"], fixed=other["used"]))
        for image in waiting:
            image.takes = True
            self._take(image)

    def _known(self, image: Image) -> None:
        def note[Key](index: dict[Key, list[Image]], keys: Iterable[Key]) -> None:
            for key in keys:
                index.setdefault(key, []).append(image)

        self.all.append(image)
        note(self._by_content, image.content)
        if (seen := image.seen) is None:
            return
        self._folders |= {"/".join(names[:count]) for mark in seen.marks if (names := mark.split("/")) for count in range(1, len(names))}
        note(self._by_key, [seen.key])
        note(self._by_picture, [frozenset(seen.parts)])
        note(self._by_part, seen.parts)
        note(self._by_mark, seen.marks)
        note(self._over, seen.shows)
        note(self._by_home, [seen.home])
        note(self._back, [seen.home] if image.asked == "back" else [])
        words = in_words(seen.title)
        note(self._called, ((seen.home, name) for name in called(seen)))
        note(self._after, ((seen.home, name) for name in called_after(seen)))
        note(self._begins, ((seen.home, words[:count]) for count in range(1, len(words))))
        note(self._joined, [(seen.home, start)] if (start := joined_from(seen)) else [])

    # --- what is there ---

    def of(self, seen: Seen) -> Image | None:
        """The image of this picture, however it was read: the one that is in, else one that is to leave."""
        found = [image for image in reversed(self._by_picture.get(frozenset(seen.parts), [])) if not image.gone or image.stays]
        return next((image for image in found if image.is_in), found[0] if found else None)

    def of_file(self, mark: str) -> list[Image]:
        """The images that hold a picture of this file, those too that are to leave."""
        return [image for image in self._by_mark.get(mark, ()) if not image.gone or image.stays]

    def sharing(self, seen: Seen) -> list[Image]:
        """The images whose place a picture would take because both are made of the same files, or some of them."""
        found = {id(image): image for part in seen.parts for image in self._by_part.get(part, ()) if image.asked == "change" or not image.gone and image.content < frozenset(seen.content)}
        return [*found.values()]

    def made_of(self, mark: str) -> bool:
        """Whether an image holds a picture of this file, or of one that was packed in it."""
        return any(image.is_in for image in self._by_mark.get(mark, ())) or mark in self._folders

    def has(self, key: str) -> bool:
        return any(image.is_in for image in self._by_key.get(key, ()))

    def shows(self, part: Part, beside: Image | None = None) -> bool:
        return any(image.is_in and image is not beside for image in self._by_part.get(part, ()))

    def _alone(self, home: str, beside: Image | None) -> Image | None:
        """The image that lies in a folder with this one, when there is no other."""
        found = (image for image in self._by_home.get(home, ()) if image.is_in and image is not beside)
        first = next(found, None)
        return first if next(found, None) is None else None

    def _that_may_show(self, seen: Seen, own: Image | None) -> Iterator[Image]:
        title = in_words(seen.title)
        for name in called_after(seen):
            yield from self._called.get((seen.home, name), ()) if name else filter(None, [self._alone(seen.home, own)])
        for mark in seen.shows:
            yield from self._by_mark.get(mark, ())
        for count in range(1, len(title)):
            yield from self._joined.get((seen.home, title[:count]), ())

    def _that_it_may_show(self, seen: Seen, own: Image | None) -> Iterator[Image]:
        for name in called(seen):
            yield from self._after.get((seen.home, name), ())
        if (seen.home, ()) in self._after:
            yield from filter(None, [self._alone(seen.home, own)])
        for mark in seen.marks:
            yield from self._over.get(mark, ())
        if start := joined_from(seen):
            yield from self._begins.get((seen.home, start), ())

    def _shown_by(self, seen: Seen, own: Image | None) -> list[tuple[Image, str]]:
        """The images that a picture shows, each with why it is set aside for it."""
        there = {id(image): image for image in self._that_it_may_show(seen, own) if image.is_in and image is not own}
        alone = self._alone(seen.home, own) if there else None
        return [(image, why) for image in there.values() if image.seen and (why := shown_in(image.seen, seen, image is alone))]

    def why_not(self, seen: Seen, own: Image | None = None) -> Shown | None:
        """Why a picture is not used by itself. An image holds the same bytes ("copy"; "" when it is made of the same files, of which
        nothing is said), or shows it. Or it holds or shows what images do that were there before: those stay until the researcher
        chooses ("instead"). ``own``: the image of this picture, when there is one."""
        content = frozenset(seen.content)
        for image in self._by_content.get(seen.content[0], ()) if content else ():
            if image.is_in and image is not own and content <= image.content:
                same = image.seen is not None and seen.marks <= image.seen.marks
                return "" if same else "copy", image.name, [image.key] if image.key else [], 1
        for image in self._that_may_show(seen, own):
            if image.seen and image.is_in and image is not own and (why := shown_in(seen, image.seen, self._alone(seen.home, own) is image)):
                return why, image.name, [image.seen.key], 1
        found = [image for image, _ in self._shown_by(seen, own) if not image.new or own is not None and own.asked == "back"]
        found += [image for part in seen.content for image in self._by_content.get(part, ()) if image.is_in and image is not own and not image.content < content]
        before = [*{id(image): image for image in found}.values()]
        return ("instead", before[0].name, [image.key for image in before if image.key], len(before)) if before else None

    # --- what changes ---

    def add(self, seen: Seen, way: str, lacks: int, passing: bool, used: bool) -> Image:
        """A picture is an image now."""
        image = Image(seen.name, frozenset(seen.content), seen, way=way, lacks=lacks, passing=passing, fixed=used, new=True)
        self._known(image)
        self._take(image)
        return image

    def _take(self, new: Image) -> None:
        """Whose place a new image takes: that of the same picture, read in another way; of the images whose files are arranged anew; of
        those whose files it holds, with more; of those that it shows, when the researcher uses it or they are as new as it is; and
        of one that the researcher does not use any more, and that shows it."""
        seen, found = new.seen, dict[int, Image]()
        if seen is None:
            return

        def taken(images: Iterable[Image], gone: bool = True) -> None:
            for image in images:
                if image is not new and not image.gone:
                    found[id(image)] = image
                    image.gone = gone

        taken([*self._by_picture[frozenset(seen.parts)]])
        taken([image for part in seen.parts for image in self._by_part[part] if image.asked == "change"], gone=False)
        taken([image for part in seen.content for image in self._by_content[part] if image.content < new.content and not image.fixed and image.is_in])
        taken([image for image, _ in self._shown_by(seen, new) if image.new or new.fixed])
        taken([image for image in self._back.get(seen.home, ()) if image.seen and shown_in(seen, image.seen, True)], gone=False)
        for image in found.values():
            image.heirs.append(new)
            new.takes = True

    def settle(self, aside: Callable[[Image], bool], covered: Callable[[Part], bool], only: str = "") -> None:
        """Which images leave, and which new ones come. One whose files were arranged anew leaves when all that it is made of is shown
        by others, or was set aside (``covered``); one that is not used any more, when there is a reason for that (``aside``); every
        other one when what takes its place comes. Where an image has to stay, what would show a part of it once more does not come.
        ``only``: those of which this was asked."""
        waiting = [image for image in self.all if (image.gone or image.asked) and (not only or image.asked == only)]
        while True:
            stuck = [image for image in waiting if not image.stays and not (
                any(new.is_in for new in image.heirs) if image.gone else aside(image) if image.asked == "back"
                else image.seen is not None and all(self.shows(part, image) or covered(part) for part in image.seen.parts))]
            for image in stuck:
                image.stays = True
                for new in image.heirs:
                    new.out = new.out or image.asked != "back"
            if not stuck:
                return
