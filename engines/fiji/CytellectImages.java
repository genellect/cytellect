import com.google.gson.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.HashMap;
import java.util.Map;
import loci.common.DebugTools;
import loci.common.services.ServiceFactory;
import loci.formats.*;
import loci.formats.ome.OMEXMLMetadata;
import loci.formats.services.OMEXMLService;

/**
 * Opens a file with Bio-Formats and hands out its planes, for the formats that no other reader of the product knows
 * (open_images.py). One request a line on the input, one answer a line on the output, until the input closes.
 * It only reads: no script, no macro, no address on a network.
 */
public class CytellectImages {
    /** A plane is read and written in pieces of about this size, so that its size has no limit. */
    static final long PIECE = 64L * 1024 * 1024;
    static IFormatReader reader;

    public static void main(String[] args) throws Exception {
        PrintStream answers = new PrintStream(new FileOutputStream(FileDescriptor.out), true, StandardCharsets.UTF_8);
        System.setOut(System.err); // what a library prints is no answer
        DebugTools.setRootLevel("OFF");
        BufferedReader requests = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = requests.readLine()) != null; ) {
            JsonObject answer;
            try {
                JsonObject request = JsonParser.parseString(line).getAsJsonObject();
                answer = request.has("open") ? open(request.get("open").getAsString(), Path.of(request.get("record").getAsString())) : plane(request);
            } catch (Throwable problem) { // also an error of a library: the next file has to be read all the same
                answer = new JsonObject();
                answer.addProperty("error", problem.getClass().getSimpleName() + ": " + problem.getMessage());
            }
            answers.println(answer);
        }
    }

    static JsonObject open(String path, Path record) throws Exception {
        if (reader != null) reader.close();
        ClassList<IFormatReader> known = new ClassList<>(IFormatReader.class);
        known.append(ImageReader.getDefaultReaderClasses());
        // One makes pictures up from the name of a file, one from a table of numbers, and one reads whatever files a text names.
        known.removeClass(loci.formats.in.FakeReader.class);
        known.removeClass(loci.formats.in.TextReader.class);
        known.removeClass(loci.formats.in.FilePatternReader.class);
        // The Store package may not extract the native library that this reader brings along (CytellectEngine.java).
        if (Boolean.getBoolean("cytellect.packaged")) known.removeClass(loci.formats.in.NDPIReader.class);
        OMEXMLService service = new ServiceFactory().getInstance(OMEXMLService.class);
        OMEXMLMetadata metadata = service.createOMEXMLMetadata();
        // A colour table that is only for the display is left alone; one that holds the colours themselves is applied.
        reader = new ChannelSeparator(new ChannelFiller(new ImageReader(known)));
        reader.setFlattenedResolutions(false);
        reader.setMetadataStore(metadata);
        reader.setId(path);
        Files.writeString(record, service.getOMEXML(metadata), StandardCharsets.UTF_8);
        JsonObject answer = new JsonObject();
        answer.addProperty("format", reader.getFormat());
        JsonArray files = new JsonArray(), pictures = new JsonArray();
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
        answer.add("files", files);
        answer.add("pictures", pictures);
        return answer;
    }

    static JsonObject plane(JsonObject request) throws Exception {
        reader.setSeries(request.get("series").getAsInt());
        reader.setResolution(0);
        int index = reader.getIndex(request.get("z").getAsInt(), request.get("c").getAsInt(), request.get("t").getAsInt());
        int width = reader.getSizeX(), height = reader.getSizeY(), tile = Math.max(1, reader.getOptimalTileHeight());
        long row = (long)width * FormatTools.getBytesPerPixel(reader.getPixelType());
        int rows = (int)Math.min(height, Math.max(tile, PIECE / row / tile * tile));
        long written = 0;
        try (OutputStream out = new BufferedOutputStream(Files.newOutputStream(Path.of(request.get("plane").getAsString())))) {
            for (int top = 0; top < height; top += rows) {
                byte[] piece = reader.openBytes(index, 0, top, width, Math.min(rows, height - top));
                out.write(piece);
                written += piece.length;
            }
        }
        JsonObject answer = new JsonObject();
        answer.addProperty("bytes", written);
        return answer;
    }
}
