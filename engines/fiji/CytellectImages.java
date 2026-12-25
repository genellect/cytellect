import com.google.gson.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.Permission;
import java.util.*;
import java.util.concurrent.LinkedBlockingQueue;
import ch.systemsx.cisd.hdf5.*;
import hdf.hdf5lib.H5;
import hdf.hdf5lib.HDF5Constants;
import loci.common.DebugTools;
import loci.common.services.ServiceFactory;
import loci.formats.*;
import loci.formats.ome.OMEXMLMetadata;
import loci.formats.services.OMEXMLService;

/**
 * Opens files with Bio-Formats and hands out their planes, for the formats that no other reader of the product knows
 * (open_images.py). After the first line, one request a line on the input, one answer a line on the output, until the input closes.
 * It only reads, and only in the folder that is given with a file (Fence): no script, no macro, no address on a network.
 */
@SuppressWarnings("removal") // SecurityManager, see Fence
public class CytellectImages {
    /** A plane is read and written in pieces of about this size, so that its size has no limit. */
    static final long PIECE = 64L * 1024 * 1024;
    /** A picture is known to be readable when a corner of it is. */
    static final int CORNER = 256;
    /** What the memory holds into which a plane is read, see region(). */
    static final byte UNREAD = 0x5a;
    /** Where the answers lie that are too long for a line: the OME record of the file that was opened last, and one plane. */
    static final Path RECORD = Path.of(System.getProperty("java.io.tmpdir"), "record.xml"), PLANE = Path.of(System.getProperty("java.io.tmpdir"), "plane.raw");

    /** A file that is open: its reader, the one of its format within that one, itself, and the folder in which the files that it names have to lie. */
    record Opened(ChannelSeparator reader, ImageReader formats, String path, String folder) { }

    static final Map<Integer, Opened> files = new HashMap<>();
    static Fence fence;

    public static void main(String[] args) throws Exception {
        PrintStream answers = new PrintStream(new FileOutputStream(FileDescriptor.out), true, StandardCharsets.UTF_8);
        System.setOut(System.err); // what a library prints is no answer
        DebugTools.setRootLevel("OFF");
        System.setSecurityManager(fence = new Fence());
        answers.println("{}"); // it has started: whatever goes wrong from now on has to do with a file
        LinkedBlockingQueue<String> requests = new LinkedBlockingQueue<>();
        Thread reading = new Thread(() -> {
            while (true) answers.println(answer(requests));
        }, "reading");
        reading.setDaemon(true);
        reading.start();
        BufferedReader input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = input.readLine()) != null; ) requests.add(line);
        // Whoever asked is gone. When it was stopped in the middle of a request, nobody waits for the rest or clears up.
        File scratch = RECORD.getParent().toFile();
        File[] left = scratch.listFiles();
        if (left != null) for (File file : left) file.delete();
        scratch.delete();
        Runtime.getRuntime().halt(0);
    }

    static JsonObject answer(LinkedBlockingQueue<String> requests) {
        JsonObject answer;
        try {
            JsonObject request = JsonParser.parseString(requests.take()).getAsJsonObject();
            int file = request.get("file").getAsInt();
            if (request.has("open")) return open(file, request);
            if (request.has("close")) return close(file);
            fence.around(files.get(file));
            try {
                return plane(files.get(file), request);
            } catch (Exception problem) { // the readers say many things when a file ends in the middle of a plane
                throw request.has("cut") ? new EOFException(problem.toString()) : problem;
            }
        } catch (Throwable problem) { // also an error of a library: the next file has to be read all the same
            answer = new JsonObject();
            answer.addProperty("error", problem.getClass().getSimpleName() + ": " + problem.getMessage());
        }
        return answer;
    }

    static JsonObject close(int file) throws IOException {
        Opened opened = files.remove(file);
        if (opened != null) opened.reader().close();
        return new JsonObject();
    }

    static JsonObject open(int file, JsonObject request) throws Exception {
        String path = request.get("open").getAsString();
        ClassList<IFormatReader> known = new ClassList<>(IFormatReader.class);
        known.append(ImageReader.getDefaultReaderClasses());
        // One makes pictures up from the name of a file, one from a table of numbers, and one reads whatever files a text names.
        known.removeClass(loci.formats.in.FakeReader.class);
        known.removeClass(loci.formats.in.TextReader.class);
        known.removeClass(loci.formats.in.FilePatternReader.class);
        // The Store package may not extract the native libraries that these readers bring along (CytellectEngine.java).
        if (Boolean.getBoolean("cytellect.packaged"))
            for (Class<? extends IFormatReader> one : List.of(loci.formats.in.NDPIReader.class, loci.formats.in.BDVReader.class,
                    loci.formats.in.CellH5Reader.class, loci.formats.in.TecanReader.class, loci.formats.in.TissueFAXSReader.class)) known.removeClass(one);
        ImageReader formats = new ImageReader(known);
        if (request.has("looped") && !request.get("looped").getAsBoolean()) withoutLoops(formats);
        // Of a recording that was stopped early it would share out the planes that are there among fewer heights.
        ((loci.formats.in.DeltavisionReader)formats.getReader(loci.formats.in.DeltavisionReader.class)).setTruncatedFileFlag(true);
        // A colour table that is only for the display is left alone; one that holds the colours themselves is applied.
        ChannelSeparator reader = new ChannelSeparator(new ChannelFiller(formats));
        Opened opened = new Opened(reader, formats, path, request.get("folder").getAsString());
        fence.around(opened);
        fence.refused.clear();
        boolean read = false;
        try {
            OMEXMLMetadata record;
            try {
                record = read(reader, formats, path, true);
            } catch (Exception problem) {
                if (fence.refused.isEmpty()) throw problem;
                // It names files that lie elsewhere. What it holds itself comes out without them.
                reader.close();
                record = read(reader, formats, path, false);
            }
            Files.writeString(RECORD, service().getOMEXML(record), StandardCharsets.UTF_8);
            JsonObject answer = described(reader);
            answer.addProperty("cut", endsEarly(opened));
            files.put(file, opened);
            read = true;
            return answer;
        } finally {
            if (!read) reader.close();
        }
    }

    static OMEXMLService service() throws Exception {
        return new ServiceFactory().getInstance(OMEXMLService.class);
    }

    /**
     * The reader of Nikon files looks for the loops of the experiment byte by byte, and leaves the search only where a name
     * ends it. In a file of a single image, which has none, it goes on through the pixels: for minutes, or without an end.
     */
    static void withoutLoops(ImageReader formats) {
        try {
            java.lang.reflect.Field searched = loci.formats.in.ND2Reader.class.getDeclaredField("imageMetadataLVProcessed");
            searched.setAccessible(true);
            searched.set(formats.getReader(loci.formats.in.ND2Reader.class), true);
        } catch (ReflectiveOperationException problem) { // another version: it searches
        }
    }

    static OMEXMLMetadata read(IFormatReader reader, ImageReader formats, String path, boolean withOthers) throws Exception {
        OMEXMLMetadata record = service().createOMEXMLMetadata();
        reader.setFlattenedResolutions(false);
        reader.setGroupFiles(withOthers);
        reader.setMetadataStore(record);
        Set<String> refused = Set.copyOf(fence.refused);
        formats.getReader(path);
        fence.refused.retainAll(refused); // without what others looked for, only to see whether the file is one of theirs
        reader.setId(path);
        // HDF5 is read by a library in C, which does not ask the fence. So far it has only read what the file is made of.
        boolean inC = formats.getReader() instanceof loci.formats.in.BDVReader || formats.getReader() instanceof loci.formats.in.CellH5Reader;
        for (String used : reader.getUsedFiles()) {
            fence.checkRead(used);
            if (inC && HDF5Factory.isHDF5File(used)) staysInside(new File(used), "/", new HashSet<>());
        }
        return record;
    }

    /** Whether all that an HDF5 file consists of lies in the folder. It may name others for a part of its tree or for the numbers of a table. */
    static void staysInside(File file, String top, Set<String> seen) throws Exception {
        long opened = H5.H5Fopen(file.getPath(), HDF5Constants.H5F_ACC_RDONLY, HDF5Constants.H5P_DEFAULT);
        try (IHDF5Reader tree = HDF5Factory.openForReading(file)) {
            Deque<String> groups = new ArrayDeque<>(List.of(top));
            while (!groups.isEmpty()) {
                String group = groups.pop();
                // A group may hold itself.
                if (!seen.add(file + " " + H5.H5Oget_info_by_name(opened, group, HDF5Constants.H5P_DEFAULT).addr)) continue;
                for (HDF5LinkInformation one : tree.object().getAllGroupMemberInformation(group, true)) {
                    if (one.isExternalLink()) {
                        File other = file.toPath().resolveSibling(one.tryGetExternalLinkFilename()).toFile();
                        fence.checkRead(other.getPath());
                        if (other.isFile()) staysInside(other, "/", seen);
                    } else if (one.isGroup()) {
                        groups.push(one.getPath());
                    } else if (one.isDataSet()) {
                        long table = H5.H5Dopen(opened, one.getPath(), HDF5Constants.H5P_DEFAULT), how = H5.H5Dget_create_plist(table);
                        boolean elsewhere = H5.H5Pget_external_count(how) > 0 || H5.H5Pget_layout(how) == HDF5Constants.H5D_VIRTUAL;
                        H5.H5Pclose(how);
                        H5.H5Dclose(table);
                        if (elsewhere) fence.refuse(file.getName() + ":" + one.getPath());
                    }
                }
            }
        } finally {
            H5.H5Fclose(opened);
        }
    }

    static JsonObject described(IFormatReader reader) throws Exception {
        JsonObject answer = new JsonObject();
        answer.addProperty("format", reader.getFormat());
        answer.addProperty("version", FormatTools.VERSION);
        JsonArray files = new JsonArray(), pictures = new JsonArray(), refused = new JsonArray();
        Map<String, Integer> places = new HashMap<>();
        for (String file : reader.getUsedFiles()) {
            places.put(file, files.size());
            files.add(file);
        }
        for (int series = 0; series < reader.getSeriesCount(); series++) {
            reader.setSeries(series);
            JsonObject picture = new JsonObject();
            picture.addProperty("X", reader.getSizeX());
            picture.addProperty("Y", reader.getSizeY());
            picture.addProperty("Z", reader.getSizeZ());
            picture.addProperty("T", reader.getSizeT());
            picture.addProperty("C", reader.getSizeC());
            // Red, green and blue of one colour picture stand together before they are taken apart.
            picture.addProperty("samples", ((ReaderWrapper)reader).getReader().getRGBChannelCount());
            picture.addProperty("type", FormatTools.getPixelTypeString(reader.getPixelType()));
            picture.addProperty("little", reader.isLittleEndian());
            picture.addProperty("bits", reader.getBitsPerPixel());
            picture.addProperty("thumbnail", reader.isThumbnailSeries());
            JsonObject further = new JsonObject(); // an axis that the file folds into C, Z or T
            for (Modulo axis : new Modulo[] {reader.getModuloC(), reader.getModuloZ(), reader.getModuloT()})
                if (axis.length() > 1) {
                    JsonObject one = new JsonObject();
                    one.addProperty("type", axis.type);
                    one.addProperty("length", axis.length());
                    further.add(axis.parentDimension, one);
                }
            picture.add("further", further);
            if (reader.getSeriesCount() > 1 && files.size() > 1) { // which of them hold this picture
                JsonArray own = new JsonArray();
                for (String file : reader.getSeriesUsedFiles()) if (places.containsKey(file)) own.add(places.get(file));
                picture.add("files", own);
            }
            pictures.add(picture);
        }
        for (String name : fence.refused) refused.add(name);
        answer.add("files", files);
        answer.add("pictures", pictures);
        answer.add("refused", refused);
        return answer;
    }

    static JsonObject plane(Opened opened, JsonObject request) throws Exception {
        IFormatReader reader = opened.reader();
        reader.setSeries(request.get("series").getAsInt());
        reader.setResolution(0);
        int index = reader.getIndex(request.get("z").getAsInt(), request.get("c").getAsInt(), request.get("t").getAsInt());
        int width = reader.getSizeX(), height = reader.getSizeY(), tile = Math.max(1, reader.getOptimalTileHeight());
        long written = 0;
        boolean cut = request.has("cut");
        if (!request.has("plane")) {
            written = region(opened, index, 0, 0, Math.min(width, CORNER), Math.min(height, CORNER), cut).length;
        } else {
            long row = (long)width * FormatTools.getBytesPerPixel(reader.getPixelType());
            int rows = (int)Math.min(height, Math.max(tile, PIECE / row / tile * tile));
            try (OutputStream out = new BufferedOutputStream(Files.newOutputStream(PLANE))) {
                for (int top = 0; top < height; top += rows) {
                    byte[] piece = region(opened, index, 0, top, width, Math.min(rows, height - top), cut);
                    out.write(piece);
                    written += piece.length;
                }
            }
        }
        JsonObject answer = new JsonObject();
        answer.addProperty("bytes", written);
        return answer;
    }

    /**
     * A part of a plane. Where a file ends early, or a file of a set is not there, many readers say nothing and leave the
     * memory that they were given as it was. So when the part ends with what stood there before, it is read once more into
     * a memory that holds something else: what differs then was not in the file.
     * Other readers fill it with a value of their own, as they do for the tiles that a slide scanner left out. In a file
     * that is known to be cut off (cut) that value is no part of the picture either, and it is changed for the second time.
     */
    static byte[] region(Opened opened, int index, int left, int top, int width, int height, boolean cut) throws Exception {
        ChannelSeparator reader = opened.reader();
        ImageReader formats = opened.formats();
        int row = width * FormatTools.getBytesPerPixel(reader.getPixelType());
        byte[] pixels = reader.openBytes(index, filled((long)row * height, UNREAD), left, top, width, height);
        // Colours that lie together are taken apart in a memory of the library's own, which begins with zeros.
        boolean together = formats.getSizeC() != reader.getSizeC() || formats.getRGBChannelCount() > 1;
        if (cut || endsWith(together ? 0 : UNREAD, pixels, row)) {
            int source = reader.getOriginalIndex(index);
            long size = (long)width * height * FormatTools.getBytesPerPixel(formats.getPixelType()) * formats.getRGBChannelCount();
            byte[] first = formats.openBytes(source, filled(size, UNREAD), left, top, width, height);
            byte[] second;
            if (cut) formats.setFillColor((byte)0xff);
            try {
                second = formats.openBytes(source, filled(size, (byte)~UNREAD), left, top, width, height);
            } finally {
                formats.setFillColor((byte)0);
            }
            if (!Arrays.equals(first, second)) throw new EOFException("The file does not have all of this plane.");
        }
        return pixels;
    }

    static byte[] filled(long size, byte value) {
        byte[] memory = new byte[Math.toIntExact(size)];
        Arrays.fill(memory, value);
        return memory;
    }

    /** Whether the first or the last row ends with this value, or any row with several of them. */
    static boolean endsWith(byte value, byte[] pixels, int row) {
        if (pixels[row - 1] == value || pixels[pixels.length - 1] == value) return true;
        for (int end = row; end <= pixels.length - row; end += row) {
            int at = end - Math.min(row, 16);
            while (at < end && pixels[at] == value) at++;
            if (at == end) return true;
        }
        return false;
    }

    /** Whether the last plane lacks its end, as after a copy that stopped. */
    static boolean endsEarly(Opened opened) {
        IFormatReader reader = opened.reader();
        for (int series = reader.getSeriesCount() - 1; series >= 0; series--) {
            reader.setSeries(series);
            if (reader.isThumbnailSeries()) continue;
            int width = Math.min(reader.getSizeX(), CORNER), height = Math.min(reader.getSizeY(), CORNER);
            try {
                region(opened, reader.getImageCount() - 1, reader.getSizeX() - width, reader.getSizeY() - height, width, height, false);
                return false;
            } catch (Exception problem) {
                return true;
            }
        }
        return false;
    }

    /**
     * What may be read: a file, the folder that is given with it, and what this program itself is made of. A file may name
     * others by any path, and by addresses on a network. Java asks here before anything is opened, whichever reader of the
     * library wants it. (Java 21, which Fiji brings, still has this; later ones do not let a program set it, and then none starts.)
     */
    static class Fence extends SecurityManager {
        final Set<String> refused = Collections.synchronizedSet(new LinkedHashSet<>());
        private final ThreadLocal<Boolean> asked = ThreadLocal.withInitial(() -> false);
        private final List<Path> own = new ArrayList<>();
        private final Path scratch = RECORD.getParent().toAbsolutePath().normalize();
        private volatile Path file, folder;

        Fence() {
            for (String name : System.getProperty("java.class.path").split(File.pathSeparator)) allow(Path.of(name).toAbsolutePath().getParent());
            allow(Path.of(System.getProperty("java.home")));
            allow(scratch);
            for (String name : new String[] {"/dev/random", "/dev/urandom"}) if (new File(name).exists()) allow(Path.of(name));
        }

        private void allow(Path place) {
            own.add(place.toAbsolutePath().normalize());
            own.add(real(place));
        }

        /** Called before each request, with the file that it is about. */
        void around(Opened opened) {
            asked.set(true);
            try {
                file = Path.of(opened.path()).toAbsolutePath().normalize();
                folder = real(Path.of(opened.folder()));
            } finally {
                asked.set(false);
            }
        }

        /** Where a path leads when every link in it is followed. Its last parts need not be there. */
        private static Path real(Path path) {
            try {
                return path.toRealPath();
            } catch (IOException problem) {
                Path parent = path.getParent();
                return parent == null ? path : real(parent).resolve(path.getFileName());
            }
        }

        private boolean isOwn(Path path) {
            return own.stream().anyMatch(path::startsWith);
        }

        /** Whether somebody only wants to know what is there: some readers look around in the folders above. */
        private static boolean isLook() {
            return StackWalker.getInstance(StackWalker.Option.RETAIN_CLASS_REFERENCE).walk(calls -> calls
                .map(StackWalker.StackFrame::getDeclaringClass).filter(type -> type != Fence.class).findFirst()).orElse(null) == File.class;
        }

        @Override public void checkRead(String name) {
            if (asked.get()) return; // to see where a link leads is to read, too
            asked.set(true);
            try {
                Path path = Path.of(name).toAbsolutePath().normalize();
                if (path.equals(file) || folder == null) return;
                // The name comes first: only to ask whether "\\\\computer\\folder" is there would already call that computer.
                if (isOwn(path) || path.getRoot().equals(folder.getRoot())) {
                    Path real = real(path);
                    if (real.startsWith(folder) || isOwn(real) || isLook()) return;
                }
            } catch (InvalidPathException problem) { // no file has such a name
                if (isLook()) return;
            } finally {
                asked.set(false);
            }
            refuse(name);
        }

        private void refuse(String what) {
            refused.add(what);
            throw new SecurityException("outside of the folder");
        }

        @Override public void checkRead(String name, Object context) { checkRead(name); }
        @Override public void checkConnect(String host, int port) { refuse(host); }
        @Override public void checkConnect(String host, int port, Object context) { refuse(host); }
        @Override public void checkExec(String command) { refuse(command); }
        @Override public void checkWrite(String name) { if (!Path.of(name).toAbsolutePath().normalize().startsWith(scratch)) refuse(name); }
        @Override public void checkDelete(String name) { checkWrite(name); }
        @Override public void checkPermission(Permission permission) { } // all else is as it was
        @Override public void checkPermission(Permission permission, Object context) { }
    }
}
