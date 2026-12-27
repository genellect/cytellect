"""The images of a workspace while an import is read: those that are there, and those that are made now (docs/generic-regions.md,
"What always holds").

An image that is there stays as it is until the researcher asks for that image. A picture that is none yet has to say why it should
be one: not when an image holds the same or shows it. Where a picture takes the place of images, both sides are settled together
at the end (``settle``), so that the exchange is one step: an image leaves only when all of it is shown by others.

Files that lie together say by their names what belongs together. Between two folders or two imports only the bytes do: a copy of a
file of an image stands for that image, and what lies beside the copy belongs to it.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from .import_seen import Seen, called, called_after, in_words, joined_from, shown_in

type Part = tuple[str, int]  # a file, and the number of the picture in it
type Shown = tuple[str, str | None, list[Image], int]  # why a picture is set aside, for whom, by name and with the images, and for how many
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
    new: bool = False  # made since the reading was asked for, and not for one that was there before
    gone: bool = False  # another one takes its place
    stays: bool = False  # it was to leave, and cannot
    out: bool = False  # it was to come, and cannot
    heirs: list[Image] = field(default_factory=list)  # that take its place
    why: str = "copy"  # what it is to those: a part of the same files, or a tile or a view of them
    takes: bool = False  # it takes the place of others: so it comes with the end of the reading
    copy_of: Image | None = None  # this is none itself: a copy, and what its name and its folder say here holds for that image

    @property
    def key(self) -> str | None:
        return self.seen.key if self.seen else None

    @property
    def leaves(self) -> bool:
        return (self.gone or bool(self.asked)) and not self.stays

    @property
    def is_in(self) -> bool:
        return not self.leaves and not self.out and (self.copy_of is None or self.copy_of.is_in)

    @property
    def made(self) -> bool:
        """Whether it was made by this job, and not only read once more in another one."""
        return self.id is None or self.takes or self.new

    @property
    def itself(self) -> Image:
        return self.copy_of or self


def note[Key](image: Image, index: dict[Key, list[Image]], keys: Iterable[Key]) -> None:
    for key in keys:
        index.setdefault(key, []).append(image)


class Images:
    def __init__(self, rows: Iterable[Mapping[str, Any]] = (), others: Iterable[Mapping[str, Any]] = (), use: frozenset[str] = frozenset(),
                 former: Iterable[Mapping[str, Any]] = (), copies: frozenset[str] = frozenset(), set_aside: Iterable[Mapping[str, Any]] = ()):
        """``rows``: the images of this import (told_of in the worker), with those that wait for the end of the reading; ``others``:
        the other ones of the workspace. ``use``: the keys of the pictures that the researcher uses although they were set aside.
        ``former``: images that are gone; an image of another import may have their place. ``copies``: the keys of the pictures that
        were set aside for images that were there before. ``set_aside``: what the imports of the
        workspace set aside before, by what is in it, and for which images."""
        rows, others = [*rows], [*others]
        self.use, self.copies = use, copies
        self.blank: Callable[[Seen, str], bool] = lambda seen, digest: False  # whether a file of a picture holds one value; the reading knows
        self.all = list[Image]()
        self._by_picture = dict[frozenset[Part], list[Image]]()
        self._by_part, self._by_content = dict[Part, list[Image]](), dict[Part, list[Image]]()
        self._by_mark = dict[str, list[Image]]()
        self._by_key, self._folders = dict[str, list[Image]](), set[str]()
        self._back, self._copies = dict[str, list[Image]](), dict[str, Image]()
        # With the copies: by their folder and by their files, and what an image lays over each other by the files of that.
        self._by_home, self._beside, self._over = (dict[str, list[Image]]() for _ in range(3))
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
        self.sizes = {size for one in (*rows, *others) for size in one["bytes"]}
        self._digests = {digest for image in self.all for digest, _ in image.content}
        self._laid = dict[frozenset[Part], tuple[str, Image]]()  # what was set aside for an image, by what is in its files
        there = {image.id: image for image in self.all}
        self._left = {frozenset((mark, number) for mark, number in one["parts"]): (one["left_for"]["why"], there[one["left_for"]["id"]]) for one in former if one["left_for"]}
        self._set_aside = dict[Part, list[tuple[frozenset[Part], str, list[tuple[Image, Seen]]]]]()
        for one in set_aside:
            told = frozenset((digest, number) for digest, number in one["content"]), one["why"], [(there[by["id"]], Seen.of_kept(by["made_of"])) for by in one["images"]]
            for part in told[0]:
                self._set_aside.setdefault(part, []).append(told)
        for image in waiting:
            image.takes = True
            self._take(image)

    def _known(self, image: Image) -> None:
        self.all.append(image)
        note(image, self._by_content, image.content)
        if (seen := image.seen) is None:
            return
        self._folders |= {"/".join(names[:count]) for mark in seen.marks if (names := mark.split("/")) for count in range(1, len(names))}
        note(image, self._by_key, [seen.key])
        note(image, self._by_picture, [frozenset(seen.parts)])
        note(image, self._by_part, seen.parts)
        note(image, self._by_mark, seen.marks)
        note(image, self._back, [seen.home] if image.asked == "back" else [])
        self._lies(image, seen)

    def _lies(self, image: Image, seen: Seen) -> None:
        """What the names of a picture say, and its folder."""
        words = in_words(seen.title)
        note(image, self._beside, seen.marks)
        note(image, self._over, seen.shows)
        note(image, self._by_home, [seen.home])
        note(image, self._called, ((seen.home, name) for name in called(seen)))
        note(image, self._after, ((seen.home, name) for name in called_after(seen)))
        note(image, self._begins, ((seen.home, words[:count]) for count in range(1, len(words))))
        note(image, self._joined, [(seen.home, start)] if (start := joined_from(seen)) else [])

    def laid(self, seen: Seen, why: str, images: Sequence[Image]) -> None:
        """A picture was set aside for an image. One that the image holds already stands for that image from now on; a copy of any other
        is to the image what this one is."""
        if why != "copy":
            self._laid.update({frozenset(seen.content): (why, image) for image in images[:1] if why not in ("", "instead")})
        elif seen.key not in self._copies and (image := self._holding(seen)) is not None:
            self._copies[seen.key] = copy = Image(image.name, image.content, seen, copy_of=image)
            self._lies(copy, seen)

    def is_copy(self, sizes: Iterable[int], digests: Callable[[], Iterable[str]]) -> bool:
        """Whether all files with these sizes are copies of files of the images that were there before. What is in them is only asked
        for when that may be."""
        return self.sizes.issuperset(sizes) and self._digests.issuperset(digests())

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

    def by_key(self, key: str) -> Image | None:
        """The image of a picture, or the one that it is a copy of."""
        found = [*self._by_key.get(key, ()), *(copy.itself for copy in filter(None, [self._copies.get(key)]) if copy.is_in)]
        return next((image for image in found if image.is_in), None)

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
            yield from self._beside.get(mark, ())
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
        there = {id(image): image for image in self._that_it_may_show(seen, own) if image.is_in and image.itself is not own}
        alone = self._alone(seen.home, own) if there else None
        return [(image, why) for image in there.values() if image.seen and (why := shown_in(image.seen, seen, image is alone))]

    def why_not(self, seen: Seen, own: Image | None = None) -> Shown | None:
        """Why a picture is not used by itself. An image holds the same bytes ("copy"; "" when it is made of the same files, of which
        nothing is said), or shows it. Or it holds or shows what images do that were there before: those stay until the researcher
        chooses ("instead"). ``own``: the image of this picture, when there is one."""
        if (image := self._holding(seen, own)) is not None:
            return "" if image.seen is not None and seen.marks <= image.seen.marks else "copy", image.name, [image], 1
        for left in filter(None, (self._left.get(frozenset(seen.parts)), self._laid.get(frozenset(seen.content)))) if own is None else ():
            if left[1].is_in:
                return left[0], left[1].name, [left[1]], 1
        for image in self._that_may_show(seen, own):
            if image.seen and image.is_in and image.itself is not own and (why := shown_in(seen, image.seen, self._alone(seen.home, own) is image)):
                return why, image.name, [image.itself], 1
        content, was_aside = frozenset(seen.content), seen.key in self.copies
        found = [image.itself for image, _ in self._shown_by(seen, own) if not image.itself.new or own is not None and own.asked == "back"]
        found += [image for part in seen.content for image in self._by_content.get(part, ())
                  if image.is_in and image is not own and (was_aside and not image.new or not image.content < content) and not self._only_blank(seen, image)]
        before = [*{id(image): image for image in found}.values()]
        if before:
            return "instead", before[0].name, before, len(before)
        why, there = self._told_before(seen) if own is None or own.fixed or own.asked == "back" else ("", [])
        return (why, there[0][0].name, [image for image, _ in there], len(there) if why == "instead" else 1) if there else None

    def _only_blank(self, seen: Seen, image: Image) -> bool:
        """Whether all that two images of several files have in common are pictures of one value, such as those of a stain that no cell
        has: they are the same in every place, and tell none."""
        content = frozenset(seen.content)
        shared = content & image.content
        return shared < content and shared < image.content and all(self.blank(seen, digest) for digest, _ in shared)

    def _told_before(self, seen: Seen) -> tuple[str, list[tuple[Image, Seen]]]:
        """Why the same bytes were set aside before, maybe in another import, and the images for which they were, as far as these are there."""
        content = frozenset(seen.content)
        for told, why, images in self._set_aside.get(seen.content[0], ()) if content else ():
            if content <= told and (there := [(image, by) for image, by in images if image.is_in]):
                return why, there
        return "", []

    def _holding(self, seen: Seen, own: Image | None = None) -> Image | None:
        """An image that holds the same bytes, and maybe more."""
        content = frozenset(seen.content)
        return next((image for image in self._by_content.get(seen.content[0], ()) if image.is_in and image is not own and content <= image.content), None) if content else None

    # --- what changes ---

    def leaves_for(self, image: Image) -> tuple[str, list[Image]] | None:
        """Whether an image whose files are arranged anew leaves for one that was made just now, before it had its turn, and that holds or
        shows it: why, and for which one."""
        shown = self.why_not(image.seen, image) if image.seen else None
        if shown is None or shown[0] == "instead" or not (new := shown[2][0]).made:
            return None
        image.why, new.takes = shown[0] or image.why, True
        new.new = new.new and image.new
        image.heirs += [] if new in image.heirs else [new]
        return shown[0], [new]

    def stays_as_it_is(self, image: Image) -> None:
        """The files of an image were to be arranged anew, and it is what it was. What was made just now, before it had its turn, and
        only shows a part of it, does not come."""
        image.asked = ""
        for new, why in self._shown_by(image.seen, image) if image.seen else ():
            if new.seen and new.made and new.takes and not new.fixed:
                new.out = True
                self.laid(new.seen, why, [image])

    def add(self, seen: Seen, way: str, lacks: int, passing: bool, used: bool) -> Image:
        """A picture is an image now."""
        if copy := self._copies.pop(seen.key, None):
            copy.out = True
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
        for image, why in self._shown_by(seen, new):
            for own in [one for one in self._by_content[next(iter(image.itself.content))] if one.content == image.itself.content and one.is_in and one is not new]:
                if (own.new or new.fixed) and not own.fixed:
                    own.why = why
                    self._laid[own.content] = why, new  # its file may lie in another folder, which says nothing of this
                    taken([own])
        why, there = self._told_before(seen) if new.fixed else ("", [])
        for own, by in there if why == "instead" else ():
            if own is not new and not own.fixed and not own.gone and (shown := shown_in(replace(by, home=seen.home), seen, True)):
                own.why = shown
                self._laid[own.content] = shown, new
                taken([own])
        taken([image for image in self._back.get(seen.home, ()) if image.seen and shown_in(seen, image.seen, True)], gone=False)
        for image in found.values():
            image.heirs.append(new)
            new.takes = True
            new.new = new.new and image.new  # what stands for an image that was there stays like that one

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
