#import <Foundation/Foundation.h>
NS_ASSUME_NONNULL_BEGIN
@interface EmbeddingBridge : NSObject
- (instancetype)initWithModelPath:(NSString *)path;
- (nullable NSArray<NSNumber *> *)embed:(NSString *)text;
@property(nonatomic, readonly) NSString *status;
@end
NS_ASSUME_NONNULL_END
