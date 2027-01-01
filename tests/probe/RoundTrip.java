import com.android.tools.smali.dexlib2.DexFileFactory;

class RoundTrip {
    public static void main(String[] args) throws Exception {
        var dex = DexFileFactory.loadDexFile(args[0], null);
        DexFileFactory.writeDexFile(args[1], dex);
    }
}
