import com.google.gson.*;
import java.io.*;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.Permission;
import java.util.*;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.stream.Stream;
import ch.systemsx.cisd.hdf5.*;
import hdf.hdf5lib.H5;
import hdf.hdf5lib.HDF5Constants;
import loci.common.*;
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
    /** What the memory holds into which a plane is read, and what stands behind the end of a file for the second look, see region(). */
    static final byte UNREAD = 0x5a, BEHIND = 0x35;
    /** Where the answers lie that are too long for a line: the OME record of the file that was opened last, and one plane. */
    static final Path RECORD = Path.of(System.getProperty("java.io.tmpdir"), "record.xml"), PLANE = Path.of(System.getProperty("java.io.tmpdir"), "plane.raw");

    /** One look at a file: its reader, and the one of its format within that one. */
    record Look(ChannelSeparator reader, ImageReader formats) { }

    /** A file that is open. The folder is the one in which the files that it names have to lie. */
    static final class Opened {
        String path, folder;
        /** The class of the reader that the contents ask for, where the name of the file does not. */
        String kind;
        /** Whether a Nikon file has loops, and whether the file is read without the others that it names. */
        boolean looped, alone;
        /** Whether no plane is believed without a second look, and whether the file is shorter than it says itself. */
        boolean doubted, cut;
        Look first, second; // the second one is opened when it is needed, see region()

        void close() throws IOException {
            if (second != null) second.reader().close();
            if (first != null) first.reader().close();
        }
    }

    /** The file does not hold a plane, or not all of it. ended: because it ends before the plane does. */
    static final class Missing extends Exception {
        final boolean ended;

        Missing(boolean ended) { this.ended = ended; }
    }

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
            Location.setIdMap(new Streams());
            while (true) answers.println(answer(requests));
        }, "reading");
        reading.setDaemon(true);
        reading.start();
        BufferedReader input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = input.readLine()) != null; ) requests.add(line);
        // Whoever asked is gone. When it was stopped in the middle of a request, nobody waits for the rest or clears up: some
        // libraries unpack a part of their own into folders there.
        try (Stream<Path> left = Files.walk(RECORD.getParent())) {
            left.sorted(Comparator.reverseOrder()).forEach(one -> one.toFile().delete());
        } catch (IOException | UncheckedIOException problem) { // the reading goes on until the end of this program, and may have removed one
        }
        Runtime.getRuntime().halt(0);
    }

    static JsonObject answer(LinkedBlockingQueue<String> requests) {
        JsonObject answer = new JsonObject();
        try {
            JsonObject request = JsonParser.parseString(requests.take()).getAsJsonObject();
            int file = request.get("file").getAsInt();
            if (request.has("open")) return open(file, request);
            if (request.has("close")) return close(file);
            fence.around(files.get(file));
            return request.has("place") ? place(files.get(file), request) : plane(files.get(file), request);
        } catch (Missing plane) {
            answer.addProperty("missing", true);
            answer.addProperty("ended", plane.ended);
        } catch (Throwable problem) { // also an error of a library: the next file has to be read all the same
            answer.addProperty("error", problem.getClass().getSimpleName() + ": " + problem.getMessage());
        }
        return answer;
    }

    static JsonObject close(int file) throws IOException {
        Opened opened = files.remove(file);
        if (opened != null) opened.close();
        return new JsonObject();
    }

    static JsonObject open(int file, JsonObject request) throws Exception {
        Opened opened = new Opened();
        opened.path = request.get("open").getAsString();
        opened.folder = request.get("folder").getAsString();
        opened.kind = request.has("kind") ? "loci.formats.in." + request.get("kind").getAsString() : null;
        opened.looped = !request.has("looped") || request.get("looped").getAsBoolean();
        opened.cut = request.has("cut");
        opened.doubted = opened.cut || request.has("doubted");
        fence.around(opened);
        fence.refused.clear();
        boolean read = false;
        try {
            OMEXMLMetadata record = service().createOMEXMLMetadata();
            try {
                opened.first = look(opened, record);
            } catch (Exception problem) {
                if (fence.refused.isEmpty()) throw problem;
                // It names files that lie elsewhere. What it holds itself comes out without them.
                opened.alone = true;
                record = service().createOMEXMLMetadata();
                opened.first = look(opened, record);
            }
            Files.writeString(RECORD, service().getOMEXML(record), StandardCharsets.UTF_8);
            JsonObject answer = described(opened.first.reader());
            answer.addProperty("cut", endsEarly(opened));
            files.put(file, opened);
            read = true;
            return answer;
        } finally {
            if (!read) opened.close();
        }
    }

    /** A reader that has opened the file. */
    static Look look(Opened opened, OMEXMLMetadata record) throws Exception {
        ClassList<IFormatReader> known = new ClassList<>(IFormatReader.class);
        if (opened.kind != null) known.addClass(Class.forName(opened.kind).asSubclass(IFormatReader.class)); // it is asked first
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
        if (opened.kind != null) {
            java.lang.reflect.Field byName = FormatReader.class.getDeclaredField("suffixNecessary");
            byName.setAccessible(true);
            byName.set(formats.getReaders()[0], false);
        }
        if (!opened.looped) withoutLoops(formats);
        // Of a recording that was stopped early it would share out the planes that are there among fewer heights.
        ((loci.formats.in.DeltavisionReader)formats.getReader(loci.formats.in.DeltavisionReader.class)).setTruncatedFileFlag(true);
        // A colour table that is only for the display is left alone; one that holds the colours themselves is applied.
        ChannelSeparator reader = new ChannelSeparator(new ChannelFiller(formats));
        boolean read = false;
        try {
            read(reader, formats, opened.path, record, !opened.alone);
            read = true;
            return new Look(reader, formats);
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

    static void read(IFormatReader reader, ImageReader formats, String path, OMEXMLMetadata record, boolean withOthers) throws Exception {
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
        IFormatReader reader = opened.first.reader();
        int series = request.get("series").getAsInt();
        reader.setSeries(series);
        reader.setResolution(0);
        int index = reader.getIndex(request.get("z").getAsInt(), request.get("c").getAsInt(), request.get("t").getAsInt());
        int width = reader.getSizeX(), height = reader.getSizeY(), tile = Math.max(1, reader.getOptimalTileHeight());
        long written = 0;
        if (!request.has("plane")) {
            written = region(opened, series, index, 0, 0, Math.min(width, CORNER), Math.min(height, CORNER)).length;
        } else {
            long row = (long)width * FormatTools.getBytesPerPixel(reader.getPixelType());
            int rows = (int)Math.min(height, Math.max(tile, PIECE / row / tile * tile));
            try (OutputStream out = new BufferedOutputStream(Files.newOutputStream(PLANE))) {
                for (int top = 0; top < height; top += rows) {
                    byte[] piece = region(opened, series, index, 0, top, width, Math.min(rows, height - top));
                    out.write(piece);
                    written += piece.length;
                }
            }
        }
        JsonObject answer = new JsonObject();
        answer.addProperty("bytes", written);
        return answer;
    }

    /** Where the pixels of a frame of a Nikon file begin. */
    static JsonObject place(Opened opened, JsonObject request) {
        ChannelSeparator reader = opened.first.reader();
        int series = request.get("series").getAsInt();
        reader.setSeries(series);
        int index = reader.getIndex(request.get("z").getAsInt(), 0, request.get("t").getAsInt());
        long[] places = ((loci.formats.in.ND2Reader)opened.first.formats().getReader()).getOffsets()[series];
        JsonObject answer = new JsonObject();
        answer.addProperty("place", places[(int)((long)index * places.length / reader.getImageCount())]); // the colours of a frame have one place
        return answer;
    }

    /**
     * A part of a plane, when the file holds all of it. Many readers say nothing when a file of a set is not there, or when the
     * file ends early: they leave the memory that they were given as it was, or fill it.
     * So a part that ends with what stood there before is read once more into a memory that holds something else. And when more
     * was asked for than the file has, a second reader looks at the part, for which the file goes on behind its end. What
     * differs between the two hangs on what is not there. What does not is whole, whatever the file says of its own length.
     */
    static byte[] region(Opened opened, int series, int index, int left, int top, int width, int height) throws Exception {
        Look first = opened.first;
        int row = width * FormatTools.getBytesPerPixel(first.reader().getPixelType());
        Ending.passed = false;
        byte[] pixels = null;
        try {
            pixels = first.reader().openBytes(index, filled((long)row * height, UNREAD), left, top, width, height);
            // Colours that lie together are taken apart in a memory of the library's own, which begins with zeros.
            boolean together = first.formats().getSizeC() != first.reader().getSizeC() || first.formats().getRGBChannelCount() > 1;
            if (!Ending.passed && endsWith(together ? 0 : UNREAD, pixels, row)
                && !Arrays.equals(raw(first, series, index, left, top, width, height, UNREAD), raw(first, series, index, left, top, width, height, (byte)~UNREAD)))
                throw new Missing(Ending.passed);
        } catch (Exception problem) {
            if (problem instanceof Missing || !Ending.passed) throw problem;
            pixels = null;
        }
        if (pixels != null && !Ending.passed && !opened.doubted) return pixels;
        byte[] one = pixels == null ? further(opened, series, index, left, top, width, height, UNREAD) : raw(first, series, index, left, top, width, height, UNREAD);
        byte[] other = further(opened, series, index, left, top, width, height, BEHIND);
        if (one == null || other == null || !Arrays.equals(one, other)) throw new Missing(Ending.passed || opened.cut);
        return pixels != null ? pixels : opened.second.reader().openBytes(index, left, top, width, height);
    }

    /** The same part as the file holds it: colours that lie together are not taken apart. */
    static byte[] raw(Look look, int series, int index, int left, int top, int width, int height, byte before) throws Exception {
        ImageReader formats = look.formats();
        look.reader().setSeries(series);
        long size = (long)width * height * FormatTools.getBytesPerPixel(formats.getPixelType()) * formats.getRGBChannelCount();
        return formats.openBytes(look.reader().getOriginalIndex(index), filled(size, before), left, top, width, height);
    }

    /** What the second look finds there, when the file goes on with this byte. Nothing when it finds none even so. */
    static byte[] further(Opened opened, int series, int index, int left, int top, int width, int height, byte behind) {
        boolean ended = Ending.passed;
        try {
            Ending.goOn(behind);
            if (opened.second == null) {
                opened.second = look(opened, service().createOMEXMLMetadata());
                // Some readers put a value of their own where they know that the file has no more. In a whole file it stands
                // where a slide scanner left a tile out, and is no sign of anything.
                if (opened.cut) opened.second.formats().setFillColor(BEHIND);
            }
            Ending.endless = true;
            Ending.passed = false;
            byte[] found = raw(opened.second, series, index, left, top, width, height, behind);
            return Ending.passed || opened.doubted ? found : null; // a reader that asks for nothing has kept what it read before
        } catch (Exception | OutOfMemoryError problem) {
            return null;
        } finally {
            Ending.passed |= ended;
            Ending.stop();
        }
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

    /** Whether the file ends before its last plane does, as after a copy that stopped. */
    static boolean endsEarly(Opened opened) {
        IFormatReader reader = opened.first.reader();
        for (int series = reader.getSeriesCount() - 1; series >= 0; series--) {
            reader.setSeries(series);
            if (reader.isThumbnailSeries()) continue;
            int width = Math.min(reader.getSizeX(), CORNER), height = Math.min(reader.getSizeY(), CORNER);
            try {
                region(opened, series, reader.getImageCount() - 1, reader.getSizeX() - width, reader.getSizeY() - height, width, height);
            } catch (Missing plane) {
                return plane.ended;
            } catch (Exception problem) { // that it cannot unpack it says nothing about its length
            }
            return false;
        }
        return false;
    }

    /** Gives every stream that a reader opens on a file. One that is packed as a whole the library opens by itself. */
    static final class Streams extends HashMap<String, Object> {
        /** Whether the library asks because it closes a stream: it would leave one open that it was given. */
        private static boolean isEnd() {
            return StackWalker.getInstance().walk(calls -> calls.limit(6).anyMatch(call ->
                call.getMethodName().equals("close") && call.getClassName().equals(RandomAccessInputStream.class.getName())));
        }

        @Override public Object get(Object name) {
            Object given = super.get(name);
            if (given != null || !(name instanceof String path) || isEnd()) return given;
            boolean packed = Set.of("zip", "gz", "bz2").contains(path.substring(path.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT));
            return !packed && new File(path).isFile() ? new Ending(path) : null;
        }
    }

    /**
     * An open file that notices when more is asked for than it has: the one of the library says nothing then. For the second
     * look at a plane it goes on behind its end, with one byte again and again.
     */
    static final class Ending extends StreamHandle {
        static boolean passed, goesOn, endless; // whether it came to that; whether it goes on; and whether it says so when it is asked for its length
        static byte behind;
        static long given; // bytes behind the end: whoever reads until a file ends has to come to an end
        private final File name;
        private NIOFileHandle real; // opened when it is read: the library also asks for a stream to learn what a file is called
        private long size, beyond; // how long it is, and how far behind its end it stands

        Ending(String name) { this.name = new File(name); }

        static void goOn(byte value) {
            goesOn = true;
            behind = value;
            given = 0;
        }

        static void stop() { goesOn = endless = false; }

        private NIOFileHandle real() throws IOException {
            if (real == null) {
                real = new NIOFileHandle(name, "r", 1 << 16);
                real.setOrder(order);
                size = real.length();
            }
            return real;
        }

        /** Whether so many bytes are there. If not, the place moves on by them when the file goes on, and otherwise its reader finds out. */
        private boolean has(int count) throws IOException {
            if (real().getFilePointer() + beyond + count <= size) return true;
            passed = true;
            if (!goesOn || (given += count) > 4 * PIECE) return true;
            seek(getFilePointer() + count);
            return false;
        }

        @Override public int read(byte[] target, int from, int count) throws IOException {
            NIOFileHandle real = real();
            long there = beyond > 0 ? 0 : size - real.getFilePointer();
            if (count <= there) return real.read(target, from, count);
            passed = true;
            int found = there > 0 ? real.read(target, from, (int)there) : 0;
            if (!goesOn || (given += count - found) > 4 * PIECE) return there > 0 ? found : -1;
            Arrays.fill(target, from + found, from + count, behind);
            seek(getFilePointer() + count - found);
            return count;
        }

        @Override public int read(byte[] target) throws IOException { return read(target, 0, target.length); }
        @Override public void readFully(byte[] target) throws IOException { read(target, 0, target.length); }
        @Override public void readFully(byte[] target, int from, int count) throws IOException { read(target, from, count); }
        @Override public byte readByte() throws IOException { return has(1) ? real.readByte() : behind; }
        @Override public int readUnsignedByte() throws IOException { return readByte() & 0xff; }
        @Override public boolean readBoolean() throws IOException { return readByte() != 0; }
        @Override public short readShort() throws IOException { return has(2) ? real.readShort() : (short)(behind * 0x101); }
        @Override public int readUnsignedShort() throws IOException { return readShort() & 0xffff; }
        @Override public char readChar() throws IOException { return (char)readShort(); }
        @Override public int readInt() throws IOException { return has(4) ? real.readInt() : behind * 0x1010101; }
        @Override public long readLong() throws IOException { return has(8) ? real.readLong() : behind * 0x101010101010101L; }
        @Override public float readFloat() throws IOException { return Float.intBitsToFloat(readInt()); }
        @Override public double readDouble() throws IOException { return Double.longBitsToDouble(readLong()); }
        @Override public String readLine() throws IOException { return beyond > 0 ? null : real().readLine(); }
        @Override public String readUTF() throws IOException { return real().readUTF(); }
        @Override public long getFilePointer() throws IOException { return real().getFilePointer() + beyond; }
        @Override public long length() throws IOException { return endless ? Long.MAX_VALUE / 4 : real().length(); }
        @Override public boolean exists() { return name.exists(); }
        @Override public ByteOrder getOrder() { return order; }
        @Override public int skipBytes(int count) throws IOException { return (int)skipBytes((long)count); }
        @Override protected void resetStream() { }

        @Override public long skipBytes(long count) throws IOException {
            seek(getFilePointer() + Math.max(0, count));
            return Math.max(0, count);
        }

        @Override public void seek(long place) throws IOException {
            real();
            beyond = Math.max(0, place - size);
            real.seek(place - beyond);
        }

        @Override public void setOrder(ByteOrder order) {
            this.order = order;
            if (real != null) real.setOrder(order);
        }

        @Override public void close() throws IOException { if (real != null) real.close(); }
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
                file = Path.of(opened.path).toAbsolutePath().normalize();
                folder = real(Path.of(opened.folder));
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
