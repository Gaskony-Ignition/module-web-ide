package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.named;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.inductiveautomation.ignition.common.model.values.QualityCode;
import com.inductiveautomation.ignition.common.tags.TagUtilities;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.config.TagConfiguration;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

/**
 * Folders of an import that hold no tag, only folders or nothing. The platform's import takes them for folders of UDT
 * definitions: at a provider's root it makes them in {@code _types_}, and anywhere else it refuses the whole document. So
 * they are left out of it and saved where the document has them.
 */
final class BareFolders {

    private BareFolders() {
    }

    static boolean isOne(TagPath base, JsonObject typed) {
        JsonObject tag = named(typed);
        return !isInTypes(base) && !NewTags.TYPES.equalsIgnoreCase(TagRouteHandler.nameIn(tag)) && holdsNoTag(tag);
    }

    /** Among the definitions such a folder is imported as any other. */
    static boolean isInTypes(TagPath base) {
        return (base.toStringPartial() + "/").regionMatches(true, 0, NewTags.TYPES + "/", 0, NewTags.TYPES.length() + 1);
    }

    private static boolean holdsNoTag(JsonObject typed) {
        JsonObject tag = named(typed);
        return "Folder".equalsIgnoreCase(NewTags.text(tag.get("tagType")))
            && children(tag).stream().allMatch(BareFolders::holdsNoTag);
    }

    /** The document without those folders, which go into {@code out}; the same object when it has none. */
    static JsonObject takeOut(TagPath base, JsonObject document, List<JsonObject> out) {
        List<JsonObject> tags = NewTags.listed(document);
        JsonArray others = new JsonArray();
        for (JsonObject tag : tags) {
            if (isOne(base, tag)) {
                out.add(tag);
            } else {
                others.add(tag);
            }
        }
        if (out.isEmpty()) {
            return document;
        }
        JsonObject rest = new JsonObject();
        rest.add("tags", others);
        return rest;
    }

    /** Make them. Only the choices that write over a tag set anything of a folder that is there. */
    static List<QualityCode> make(TagProvider provider, TagPath base, List<JsonObject> folders, CollisionPolicy policy)
            throws Exception {
        boolean writesOver = policy == CollisionPolicy.Overwrite || policy == CollisionPolicy.MergeOverwrite;
        List<TagConfiguration> configs = new ArrayList<>();
        for (JsonObject folder : folders) {
            add(provider, base, folder, writesOver, configs);
        }
        return configs.isEmpty() ? List.of()
            : provider.saveTagConfigsAsync(configs, CollisionPolicy.MergeOverwrite, SecurityContext.systemContext())
                .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS);
    }

    private static void add(TagProvider provider, TagPath parent, JsonObject folder, boolean writesOver,
                            List<TagConfiguration> out) throws Exception {
        String name = TagRouteHandler.nameIn(named(folder));
        TagPath path = name == null ? null : NewTags.childPath(parent, name);
        if (path == null) {
            return;
        }
        String there = NewTags.kindAt(provider, path);
        if (there == null || writesOver && "Folder".equals(there)) {
            out.addAll(TagUtilities.toTagConfiguration(HandlerSupport.WHOLE_GSON.toJson(folder), parent));
        } else if ("Folder".equals(there)) {
            for (JsonObject child : children(named(folder))) {
                add(provider, path, child, false, out);
            }
        }
        // Over another kind of tag nothing is made: the read-back says so.
    }
}
