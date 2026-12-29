group = "dev.droidworks"

patches {
    about {
        name = "DroidWorks"
        description = "App-specific patches for DroidWorks"
        source = "https://github.com/DevGuyRash/droidworks"
        author = "DroidWorks"
        contact = "https://github.com/DevGuyRash/droidworks/issues"
        website = source
        license = "NOASSERTION"
    }
}

kotlin {
    sourceSets.main {
        kotlin.srcDirs(rootDir.resolve("apps").listFiles().orEmpty()
            .map { it.resolve("patches") }.filter { it.isDirectory })
    }
}

tasks.jar {
    archiveFileName.set("droidworks.mpp")
}
