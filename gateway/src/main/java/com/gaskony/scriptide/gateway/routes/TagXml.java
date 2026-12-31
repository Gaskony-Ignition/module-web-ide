package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.transform.OutputKeys;
import javax.xml.transform.TransformerFactory;
import javax.xml.transform.dom.DOMSource;
import javax.xml.transform.stream.StreamResult;
import java.io.ByteArrayInputStream;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Tag XML helpers. The platform's importer picks its decoder by one thing: a
 * {@code MinVersion="..."} attribute. With it the document is the 8.x export
 * (nested {@code <Tags>}, imported under the base path as the Designer does);
 * without it the document is the pre-8 flat format, where every {@code <Tag>}
 * names its parent with a {@code path} attribute counted from the PROVIDER root
 * and the platform ignores the base path.
 */
final class TagXml {

    private static final Logger logger = LoggerFactory.getLogger(TagXml.class);

    private static final Pattern MIN_VERSION = Pattern.compile("MinVersion=\"(.*?)\"");

    private TagXml() {
    }

    /** True for the 8.x export, which the platform imports faithfully as it stands. */
    static boolean isCurrentFormat(String xml) {
        return xml != null && MIN_VERSION.matcher(xml).find();
    }

    /**
     * Moves a pre-8 flat document under {@code basePath} (a provider-relative
     * path, empty for the provider root) by prefixing every {@code path}
     * attribute. Tags with no attribute are children nested inside a parent tag
     * and move with it.
     */
    static String rebaseLegacy(String xml, String basePath) throws Exception {
        if (basePath == null || basePath.isEmpty()) {
            return xml;
        }
        Document doc = parse(xml);
        NodeList tags = doc.getElementsByTagName("Tag");
        for (int i = 0; i < tags.getLength(); i++) {
            Element tag = (Element) tags.item(i);
            if (tag.hasAttribute("path")) {
                String own = tag.getAttribute("path");
                tag.setAttribute("path", own.isEmpty() ? basePath : basePath + "/" + own);
            }
        }
        // The platform builds the folders above a tag from the document alone; with
        // none naming the base path's own segments it fails ("name is null"), so the
        // base's ancestors travel with the document as explicit folders.
        Element root = doc.getDocumentElement();
        org.w3c.dom.Node first = root.getFirstChild();
        int end = 0;
        while (end < basePath.length()) {
            int slash = basePath.indexOf('/', end);
            int stop = slash < 0 ? basePath.length() : slash;
            Element folder = doc.createElement("Tag");
            folder.setAttribute("name", basePath.substring(end, stop));
            folder.setAttribute("type", "Folder");
            folder.setAttribute("path", end == 0 ? "" : basePath.substring(0, end - 1));
            root.insertBefore(folder, first);
            end = stop + 1;
        }
        return write(doc);
    }

    /**
     * Gives every folder of the document whose name is taken a free one ({@link KeepBoth}). In a pre-8 document, whose
     * paths count from {@code base} here, every tag whose name is taken gets one: there the platform's own renaming
     * renames the folders above the base path as well.
     */
    static String renameTaken(String xml, TagPath base, KeepBoth names) throws Exception {
        Document doc = parse(xml);
        boolean legacy = !isCurrentFormat(xml);
        Map<Element, TagPath> tops = new LinkedHashMap<>();
        for (Element tag : topTags(doc)) {
            boolean atRoot = !legacy && base.toStringPartial().isEmpty();
            if (atRoot && NewTags.TYPES.equalsIgnoreCase(tag.getAttribute("name"))) {
                tags(tag).forEach(each -> tops.put(each, NewTags.childPath(base, NewTags.TYPES)));
            } else if (atRoot && isOnlyTypes(tag)) {
                tops.put(tag, NewTags.childPath(base, NewTags.TYPES));
            } else if (tag.getAttribute("path").isEmpty()) {
                tops.put(tag, base);
            }
        }
        NodeList all = doc.getElementsByTagName("*");
        tops.forEach((tag, parent) -> names.reserve(parent, tag.getAttribute("name")));
        Map<String, String> moved = new HashMap<>();
        for (var top : tops.entrySet()) {
            Element tag = top.getKey();
            String name = tag.getAttribute("name");
            boolean folder = "Folder".equalsIgnoreCase(tag.getAttribute("type"));
            String free = legacy && NewTags.TYPES.equalsIgnoreCase(name) ? null
                : names.newName(top.getValue(), name, folder, legacy);
            if (free != null) {
                tag.setAttribute("name", free);
                moved.put(name, free);
            }
        }
        for (int i = 0; legacy && i < all.getLength(); i++) {
            // A folder that is only named in a path is made as well.
            String folder = ((Element) all.item(i)).getAttribute("path").split("/", 2)[0];
            String free = folder.isEmpty() || moved.containsKey(folder) || NewTags.TYPES.equalsIgnoreCase(folder)
                || tops.keySet().stream().anyMatch(top -> folder.equals(top.getAttribute("name")))
                ? null : names.newName(base, folder, true, true);
            if (free != null) {
                moved.put(folder, free);
            }
        }
        if (moved.isEmpty()) {
            return xml;
        }
        for (int i = 0; i < all.getLength(); i++) {
            Element each = (Element) all.item(i);
            String type = "typeId".equalsIgnoreCase(each.getAttribute("name")) ? names.movedType(each.getTextContent()) : null;
            if (type != null) {
                each.setTextContent(type);
            }
            String[] path = each.getAttribute("path").split("/", 2);
            if (legacy && moved.containsKey(path[0])) {
                each.setAttribute("path", moved.get(path[0]) + (path.length > 1 ? "/" + path[1] : ""));
            }
        }
        return write(doc);
    }

    /**
     * The document's tags as a JSON configuration, to look for on the gateway: names, types and nesting.
     * {@code properties}: their properties too, as the document's text. {@code null} when it cannot be read here.
     */
    static JsonObject outline(String xml, boolean properties) {
        Document doc;
        try {
            doc = parse(xml);
        } catch (Exception e) {
            // The platform's own parser gives the answer.
            logger.debug("Could not read the XML to look for its tags after the import: {}", e.toString());
            return null;
        }
        JsonObject out = new JsonObject();
        JsonArray tags = new JsonArray();
        out.add("tags", tags);
        Map<String, JsonObject> folders = new HashMap<>();
        for (Element tag : topTags(doc)) {
            JsonObject json = outline(tag, properties);
            String path = tag.getAttribute("path").toLowerCase(Locale.ROOT);
            String name = tag.getAttribute("name").toLowerCase(Locale.ROOT);
            folders.put(path.isEmpty() ? name : path + "/" + name, json);
            JsonObject parent = folders.get(path);
            // One whose folder the document does not list is made too, and is not looked for.
            if (path.isEmpty()) {
                tags.add(json);
            } else if (parent != null && !path.startsWith(NewTags.TYPES)) {
                if (!parent.has("tags")) {
                    parent.add("tags", new JsonArray());
                }
                parent.getAsJsonArray("tags").add(json);
            }
        }
        return out;
    }

    private static JsonObject outline(Element tag, boolean properties) {
        JsonObject out = new JsonObject();
        for (Element property : inside(tag, "Property")) {
            NodeList cells = property.getElementsByTagName("cell");
            if (properties && !inside(property, "Dataset").isEmpty()) {
                // A list is written as a table with one column.
                JsonArray list = new JsonArray();
                for (int i = 0; i < cells.getLength(); i++) {
                    list.add(cells.item(i).getTextContent());
                }
                out.add(property.getAttribute("name"), list);
            } else if (properties && !property.getTextContent().isEmpty()) {
                out.addProperty(property.getAttribute("name"), property.getTextContent());
            }
        }
        out.addProperty("name", tag.getAttribute("name"));
        out.addProperty("tagType", tag.getAttribute("type"));
        List<Element> children = tags(tag);
        if (!children.isEmpty()) {
            JsonArray tags = new JsonArray();
            children.forEach(each -> tags.add(outline(each, properties)));
            out.add("tags", tags);
        }
        return out;
    }

    /** The document's tags; the export of a whole provider holds them in one with that type and no name. */
    private static List<Element> topTags(Document doc) {
        List<Element> out = new ArrayList<>();
        for (Element tag : tags(doc.getDocumentElement())) {
            out.addAll("Provider".equals(tag.getAttribute("type")) ? tags(tag) : List.of(tag));
        }
        return out;
    }

    private static boolean isOnlyTypes(Element tag) {
        return "UdtType".equals(tag.getAttribute("type"))
            || !tags(tag).isEmpty() && tags(tag).stream().allMatch(TagXml::isOnlyTypes);
    }

    /** The tags directly in the document's root, or in a tag's own {@code <Tags>}. */
    private static List<Element> tags(Element parent) {
        List<Element> out = new ArrayList<>(inside(parent, "Tag"));
        inside(parent, "Tags").forEach(list -> out.addAll(inside(list, "Tag")));
        return out;
    }

    private static List<Element> inside(Element parent, String name) {
        List<Element> out = new ArrayList<>();
        for (org.w3c.dom.Node node = parent.getFirstChild(); node != null; node = node.getNextSibling()) {
            if (node instanceof Element element && name.equals(element.getTagName())) {
                out.add(element);
            }
        }
        return out;
    }

    private static Document parse(String xml) throws Exception {
        DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
        // Imported files are untrusted: no DTDs, so no entity expansion or external fetches.
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
        factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
        factory.setXIncludeAware(false);
        factory.setExpandEntityReferences(false);
        return factory.newDocumentBuilder()
            .parse(new ByteArrayInputStream(xml.getBytes(StandardCharsets.UTF_8)));
    }

    private static String write(Document doc) throws Exception {
        TransformerFactory tf = TransformerFactory.newInstance();
        tf.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
        javax.xml.transform.Transformer transformer = tf.newTransformer();
        transformer.setOutputProperty(OutputKeys.ENCODING, "UTF-8");
        StringWriter out = new StringWriter();
        transformer.transform(new DOMSource(doc), new StreamResult(out));
        return out.toString();
    }
}
