import java.io.*;
import java.nio.file.*;
import loci.common.DebugTools;
import loci.common.services.ServiceFactory;
import loci.formats.*;
import loci.formats.ome.OMEXMLMetadata;
import loci.formats.services.OMEXMLService;

/**
 * A second reading of a file, for scripts/variety_run.py: the OME record of Bio-Formats and the planes of one picture, one after the
 * other as they lie in memory. It shares nothing with the product's way to use Bio-Formats (engines/fiji/CytellectImages.java).
 *
 *     java -cp "<fiji>/jars/*" scripts/variety_planes.java <file> <picture> <record.xml> <planes.raw>
 */
class VarietyPlanes {
    public static void main(String[] given) throws Exception {
        DebugTools.setRootLevel("ERROR");
        OMEXMLService records = new ServiceFactory().getInstance(OMEXMLService.class);
        OMEXMLMetadata record = records.createOMEXMLMetadata();
        try (IFormatReader file = new ChannelSeparator(new ImageReader()); OutputStream out = new BufferedOutputStream(Files.newOutputStream(Path.of(given[3])))) {
            file.setMetadataStore(record);
            file.setFlattenedResolutions(false);
            file.setId(given[0]);
            Files.writeString(Path.of(given[2]), records.getOMEXML(record));
            file.setSeries(Integer.parseInt(given[1]));
            for (int c = 0; c < file.getSizeC(); c++) for (int z = 0; z < file.getSizeZ(); z++) for (int t = 0; t < file.getSizeT(); t++) out.write(file.openBytes(file.getIndex(z, c, t)));
            System.out.printf("{\"C\": %d, \"Z\": %d, \"T\": %d, \"Y\": %d, \"X\": %d, \"type\": \"%s\", \"little\": %b, \"pictures\": %d}%n", file.getSizeC(), file.getSizeZ(), file.getSizeT(),
                file.getSizeY(), file.getSizeX(), FormatTools.getPixelTypeString(file.getPixelType()), file.isLittleEndian(), file.getSeriesCount());
        }
        System.exit(0);
    }
}
