// Compile-only shims for checking the Unity adapters without installing Unity.
// Excluded from the delivered unity/ folder. These do not emulate Unity lifecycle.
using System.Text.Json;
namespace UnityEngine
{
    public class MonoBehaviour
    {
        public T GetComponent<T>() where T : class { return null; }
    }
    public static class Debug { public static void LogWarning(object message) { } }
    public static class JsonUtility
    {
        private static readonly JsonSerializerOptions Options = new JsonSerializerOptions { IncludeFields = true };
        public static string ToJson(object value) { return JsonSerializer.Serialize(value, Options); }
        public static T FromJson<T>(string value) { return JsonSerializer.Deserialize<T>(value, Options); }
    }
}
