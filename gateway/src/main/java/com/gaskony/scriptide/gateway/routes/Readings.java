package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/**
 * What tags and their properties read, all in one batch. A reading is there in some microseconds; a configuration takes
 * the platform ten times as long, because it copies each one by way of a stream.
 */
final class Readings {

    private static final Logger logger = LoggerFactory.getLogger(Readings.class);

    private final Map<String, QualifiedValue> read = new HashMap<>();

    private Readings() {
    }

    /** {@code paths}: of tags, or of their properties, as {@code [default]a/b.DataType}. */
    static Readings of(TagProvider provider, Collection<String> paths) throws Exception {
        Readings out = new Readings();
        out.add(provider, paths);
        return out;
    }

    /** Read these as well. */
    void add(TagProvider provider, Collection<String> paths) throws Exception {
        List<String> asked = new ArrayList<>();
        List<TagPath> parsed = new ArrayList<>();
        for (String path : paths) {
            TagPath each = TagRouteHandler.parse(path);
            if (each != null) {
                asked.add(path.toLowerCase(Locale.ROOT));
                parsed.add(each);
            }
        }
        if (!parsed.isEmpty()) {
            List<QualifiedValue> values = provider.readAsync(parsed, SecurityContext.systemContext())
                .get(TagRouteHandler.TIMEOUT_SECONDS, TimeUnit.SECONDS);
            for (int i = 0; i < values.size(); i++) {
                read.put(asked.get(i), values.get(i));
            }
        }
    }

    /** As a configuration has it. {@code null} when there is no good reading, or it is a table or a document. */
    JsonElement value(String path) {
        QualifiedValue one = read.get(path.toLowerCase(Locale.ROOT));
        if (one == null || !one.getQuality().isGood()) {
            return null;
        }
        Object value = one.getValue();
        return value == null ? JsonNull.INSTANCE : value instanceof Enum<?> ? new JsonPrimitive(value.toString())
            : value instanceof Number || value instanceof Boolean || value instanceof String || value instanceof Date || value.getClass().isArray()
                ? NewTags.json(value) : null;
    }

    String text(String path) {
        return TagRouteHandler.goodText(read.get(path.toLowerCase(Locale.ROOT)));
    }

    /** Whether it was asked for and there is no such tag. */
    boolean isMissing(String path) {
        QualifiedValue one = read.get(path.toLowerCase(Locale.ROOT));
        return one != null && String.valueOf(one.getQuality()).contains("NotFound");
    }

    /** Whether the tag has a value that is not said here: it is switched off, or the value is a table or a document. */
    boolean isUntold(String path) {
        QualifiedValue one = read.get(path.toLowerCase(Locale.ROOT));
        return one != null && value(path) == null && (one.getQuality().isGood() || String.valueOf(one.getQuality()).contains("Disabled"));
    }

    /**
     * What the tag has now, from its own property, such as {@code DataType}: the platform has filled in the
     * instance's parameters, those of the instances around it included. {@code null} when there is no such tag, and for
     * a parameter that names no data type.
     */
    static String property(TagProvider provider, TagPath path, String name) {
        try {
            TagPath property = TagRouteHandler.parse(path.toStringFull() + "." + name);
            List<QualifiedValue> read = provider.readAsync(new ArrayList<>(List.of(property)),
                SecurityContext.systemContext()).get(TagRouteHandler.TIMEOUT_SECONDS, TimeUnit.SECONDS);
            return read == null || read.isEmpty() ? null : TagRouteHandler.goodText(read.get(0));
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return null;
        } catch (Exception e) {
            // Not a refusal: what is stored is compared with what was sent after the save.
            logger.debug("Could not read the {} of '{}': {}", name, path, e.toString());
            return null;
        }
    }
}
