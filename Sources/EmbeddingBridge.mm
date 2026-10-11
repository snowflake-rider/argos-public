#import "EmbeddingBridge.h"

// llama.cpp is linked only where Configuration/Local.xcconfig supplies it (physical iPhone builds).
#if ARGOS_LLAMA
#include "llama.h"
#include <vector>
#include <cmath>

@implementation EmbeddingBridge {
    llama_model *_model;
    llama_context *_context;
    NSString *_status;
}
- (NSString *)status { return _status; }
- (instancetype)initWithModelPath:(NSString *)path {
    self = [super init];
    if (!self) return nil;
    llama_backend_init();
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 99;
    _model = llama_model_load_from_file(path.UTF8String, mp);
    if (!_model) { _status = @"Model load failed"; return self; }
    auto cp = llama_context_default_params();
    cp.n_ctx = 1024; cp.n_batch = 1024; cp.n_ubatch = 1024;
    cp.n_threads = 2; cp.n_threads_batch = 2;
    cp.embeddings = true;
    cp.pooling_type = LLAMA_POOLING_TYPE_MEAN;
    cp.attention_type = LLAMA_ATTENTION_TYPE_NON_CAUSAL;
    cp.flash_attn_type = LLAMA_FLASH_ATTN_TYPE_DISABLED;
    _context = llama_init_from_model(_model, cp);
    _status = _context ? @"EmbeddingGemma 2 loaded" : @"Context init failed";
    return self;
}
- (NSArray<NSNumber *> *)embed:(NSString *)text {
    if (!_context) return nil;
    const auto vocab = llama_model_get_vocab(_model);
    const char *input = text.UTF8String;
    int size = (int)strlen(input);
    int count = -llama_tokenize(vocab, input, size, nullptr, 0, true, true);
    if (count <= 0 || count > 1024) { _status = @"Input exceeds token limit"; return nil; }
    std::vector<llama_token> tokens(count);
    count = llama_tokenize(vocab, input, size, tokens.data(), count, true, true);
    if (count <= 0) return nil;
    if (auto memory = llama_get_memory(_context)) llama_memory_clear(memory, true);
    auto batch = llama_batch_init(count, 0, 1);
    batch.n_tokens = count;
    for (int i=0; i<count; i++) {
        batch.token[i] = tokens[i]; batch.pos[i] = i;
        batch.n_seq_id[i] = 1; batch.seq_id[i][0] = 0; batch.logits[i] = 1;
    }
    int result = llama_decode(_context, batch);
    llama_batch_free(batch);
    if (result != 0) { _status = @"Embedding inference failed"; return nil; }
    const float *values = llama_get_embeddings_seq(_context, 0);
    const int dimensions = llama_model_n_embd_out(_model);
    if (!values || dimensions != 768) return nil;
    double norm = 0;
    for (int i=0; i<dimensions; i++) {
        if (!std::isfinite(values[i])) { _status = @"Non-finite embedding"; return nil; }
        norm += values[i]*values[i];
    }
    if (!(norm > 0)) return nil;
    norm = std::sqrt(norm);
    NSMutableArray *output = [NSMutableArray arrayWithCapacity:dimensions];
    for (int i=0; i<dimensions; i++) [output addObject:@(values[i]/norm)];
    _status = @"EmbeddingGemma 2 OK";
    return output;
}
- (void)dealloc {
    if (_context) llama_free(_context);
    if (_model) llama_model_free(_model);
}
@end
#else
@implementation EmbeddingBridge
- (NSString *)status { return @"Voice model runtime is not included in this build"; }
- (instancetype)initWithModelPath:(NSString *)path { return [super init]; }
- (NSArray<NSNumber *> *)embed:(NSString *)text { return nil; }
@end
#endif
