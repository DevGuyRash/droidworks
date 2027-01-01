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
        providers.gradleProperty("dwLocalApp").orNull?.let { app ->
            require(app.matches(Regex("[a-z][a-z0-9-]{0,48}")))
            kotlin.srcDir(rootDir.resolve("apps.local/$app/patches"))
        }
        kotlin.srcDirs(rootDir.resolve("apps").listFiles().orEmpty()
            .map { it.resolve("patches") }.filter { it.isDirectory })
    }
}

tasks.jar {
    archiveFileName.set("droidworks.mpp")
}

// Desktop supplies its own runtime. Exercise the pinned compiler dependency separately.
tasks.register<JavaExec>("roundTripDex") {
    classpath = configurations["compileClasspath"]
    mainClass.set(rootProject.file("tests/probe/RoundTrip.java").absolutePath)
    val input = providers.gradleProperty("probeDex")
    doFirst {
        args(input.get(), input.get() + ".roundtrip.dex")
    }
}
